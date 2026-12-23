import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
USERSCRIPT = ROOT / "userscripts" / "ankiweb-upload-helper.user.js"
FAKE_GH = """#!/bin/bash
echo "$*" >> "$CALLS"
case "$1 $2" in
  "release view") [ -n "$DRAFT" ] || exit 1; echo "$DRAFT" ;;
  "api repos/me/addon/git/ref/tags/v1.2.3") [ -n "$TAGGED" ] || exit 1; echo "{\\"object\\": {\\"type\\": \\"commit\\", \\"sha\\": \\"$TAGGED\\"}}" ;;
esac
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the release job runs on Ubuntu")
@pytest.mark.parametrize("draft, tagged, does", [
    ("", "", "release create"), ("", "built", "release create"), ("true", "built", "release upload"),
    ("false", "built", None), ("true", "another", None), ("", "another", None)])
def test_a_release_replaces_nothing_published_and_tags_only_the_built_commit(tmp_path, draft, tagged, does):
    workflow = (ROOT / ".github" / "workflows" / "addon-release.yml").read_text(encoding="utf-8")
    script = textwrap.dedent(workflow.split("- name: Attach to a draft release")[1].split("run: |\n")[1])
    (tmp_path / "gh").write_text(FAKE_GH)
    (tmp_path / "gh").chmod(0o755)
    calls = tmp_path / "calls"
    result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, env={
        **os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "CALLS": str(calls), "DRAFT": draft,
        "TAGGED": tagged, "GH_REPO": "me/addon", "TAG": "v1.2.3", "TITLE": "Demo 1.2.3", "ARTIFACT": "dist/demo.ankiaddon",
        "GITHUB_SHA": "built", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")})
    published = [line for line in calls.read_text().splitlines() if line.startswith(("release create", "release upload"))]
    assert (result.returncode == 0) == bool(does), result.stderr
    assert [line.startswith(does) for line in published] == [True] if does else not published, published


@pytest.mark.parametrize("url, ref", [
    ("https://github.com/me/addon/blob/main/docs/ankiweb.md", "main"),
    ("https://raw.githubusercontent.com/me/addon/main/docs/ankiweb.md", "main"),
    ("https://raw.githubusercontent.com/me/addon/refs/heads/main/docs/ankiweb.md", "main"),
    ("https://raw.githubusercontent.com/me/addon/refs/tags/v1.2.3/docs/ankiweb.md", "v1.2.3")])
def test_the_userscript_reads_a_link_to_a_branch_or_a_tag(url, ref):
    read = "console.log(JSON.stringify(require(process.argv[1]).parseLink(process.argv[2])))"
    result = subprocess.run([shutil.which("node"), "-e", read, str(USERSCRIPT), url], capture_output=True, text=True)
    assert json.loads(result.stdout) == {"owner": "me", "repo": "addon", "ref": ref, "path": "docs/ankiweb.md"}, result.stderr


LISTING = """# Demo
## Title
```
Demo
```
An example:
```
not this
```
## Branches
~~~
Supports: [ 26.08.0 ] - [ 26.09.3 ]
~~~
## Description
````
Code: ```x```
New: {{release_url}}
````"""


def test_the_userscript_fills_the_form_from_each_sections_first_block():
    read = """
const u = require(process.argv[1]);
const listing = u.parseListing(process.argv[2]);
const url = "https://github.com/me/addon/releases/tag/v1.2.3";
const texts = [listing.description, "No placeholder."].map((text) => u.withRelease(text, "v1.2.3", url));
const link = { owner: "me", repo: "addon" };
console.log(JSON.stringify({ listing, texts, live: texts.map((text) => u.linkedVersion(text, link)) }));
"""
    result = subprocess.run([shutil.which("node"), "-e", read, str(USERSCRIPT), LISTING], capture_output=True, text=True, encoding="utf-8")
    got, url = json.loads(result.stdout), "https://github.com/me/addon/releases/tag/v1.2.3"
    assert got["listing"] == {"title": "Demo", "branches": [["26.08.0", "26.09.3"]], "description": "Code: ```x```\nNew: {{release_url}}"}
    assert got["texts"] == [f"Code: ```x```\nNew: {url}", f"No placeholder.\n\n[What's new in v1.2.3]({url})"]
    assert got["live"] == ["v1.2.3", "v1.2.3"]


USERSCRIPT_ON_AN_INFO_PAGE = """
const store = JSON.parse(process.argv[2]);
globalThis.window = globalThis;
globalThis.location = { pathname: "/shared/info/22", search: "" };
globalThis.document = { getElementById: () => null, body: { append() {} }, createElement: () => ({ style: {}, remove() {} }) };
globalThis.GM_getValue = (key, fallback) => key in store ? store[key] : fallback;
globalThis.GM_setValue = (key, value) => { store[key] = value; };
globalThis.setInterval = (look) => look();
globalThis.setTimeout = () => 0;
require(process.argv[1]);
console.log(JSON.stringify(store));
"""


def test_the_userscript_keeps_the_links_it_saved(tmp_path):
    old, new = ({"owner": "me", "repo": repo, "ref": "main", "path": "ankiweb.md"} for repo in ("old", "new"))
    store = {"links": {"11": old}, "pending": {"link": new, "at": 32503680000000}}   # as 17f0baf saves them
    result = subprocess.run([shutil.which("node"), "-e", USERSCRIPT_ON_AN_INFO_PAGE, str(USERSCRIPT), json.dumps(store)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"links": {"11": old, "22": new}, "pending": None}

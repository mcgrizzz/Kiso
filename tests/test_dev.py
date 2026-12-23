import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from pathlib import Path

import pytest

import kiso
from kiso_dev import build, bundle, cli, project, release, shots, sync


def make_addon(tmp_path, kiso_pin="", extra=""):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nversion = "1.2.3"\n[tool.kiso]\npackage = "demo"\n'
        f'root_files = ["__init__.py", "manifest.json", "config.json"]\ndev_name = "Demo (dev)"\nkiso = "{kiso_pin}"\n'
        + extra)
    (tmp_path / "manifest.json").write_text(json.dumps({"package": "demo", "name": "Demo"}))
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "__init__.py").write_text("from .demo import thing\n")
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "__init__.py").write_text("thing = 1\n")
    (tmp_path / "demo" / "__pycache__").mkdir()
    (tmp_path / "demo" / "__pycache__" / "x.pyc").write_bytes(b"")
    return project.find(tmp_path)


def test_the_shared_workflows_call_kiso_commands_that_exist(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    commands = set(re.search(r"{([\w,-]+)}", capsys.readouterr().out)[1].split(","))
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    used = {c for f in workflows.glob("addon-*.yml") for c in re.findall(r"(?:^ +|\$\()kiso ([\w-]+)", f.read_text("utf-8"), re.M)}
    assert used and used <= commands, used - commands


@pytest.mark.parametrize("name, known", [("python-version", True), ("python", False)])
def test_the_shared_workflows_pass_only_inputs_the_setup_action_has(tmp_path, name, known):
    # actionlint knows the inputs of a local action only, so the copy uses this one by its path.
    root = Path(__file__).resolve().parents[1]
    (tmp_path / ".git").mkdir()
    shutil.copytree(root / ".github", tmp_path / ".github")
    shutil.copy(root / "action.yml", tmp_path)
    for path in (tmp_path / ".github" / "workflows").glob("addon-*.yml"):
        text = path.read_text(encoding="utf-8")
        assert "mcgrizzz/Kiso@main" in text
        path.write_text(text.replace("mcgrizzz/Kiso@main", "./").replace("  python-version: ${{", f"  {name}: ${{{{"), encoding="utf-8")
    result = subprocess.run([shutil.which("actionlint", path=sysconfig.get_path("scripts")), "-shellcheck=", "-pyflakes="],
                            cwd=tmp_path, capture_output=True, text=True)
    assert (result.returncode == 0) == known == ('input "python" is not defined' not in result.stdout), result.stdout + result.stderr


def test_the_project_comes_from_pyproject(tmp_path):
    proj = make_addon(tmp_path)
    assert (proj.package, proj.version, proj.addon_folder, proj.dev_name) == ("demo", "1.2.3", "demo", "Demo (dev)")
    assert proj.bundle_dir == tmp_path / "demo" / "_kiso"


def test_bundle_copies_kiso_once_and_marks_the_version(tmp_path):
    proj = make_addon(tmp_path)
    assert bundle.bundle(proj, quiet=True)
    assert (proj.bundle_dir / "hooks.py").is_file() and (proj.bundle_dir / "web" / "shell.js").is_file()
    assert (proj.bundle_dir / "VERSION").read_text().startswith(kiso.__version__)
    assert not bundle.bundle(proj, quiet=True)


def test_pythons_cache_files_dont_change_the_bundles_version(tmp_path):
    (tmp_path / "hooks.py").write_text("")
    before = bundle.stamp(tmp_path)
    cached = tmp_path / "__pycache__" / "hooks.pyc"
    cached.parent.mkdir()
    cached.write_bytes(b"")
    later = (tmp_path / "hooks.py").stat().st_mtime + 60
    os.utime(cached, (later, later))
    assert bundle.stamp(tmp_path) == before


def test_the_bundles_version_follows_kisos_contents_not_their_times(tmp_path):
    source = tmp_path / "hooks.py"
    source.write_text("1")
    before = bundle.stamp(tmp_path)
    os.utime(source, (1, 1))
    assert bundle.stamp(tmp_path) == before
    source.write_text("2")
    os.utime(source, (1, 1))
    assert bundle.stamp(tmp_path) != before


def test_bundle_refuses_a_kiso_version_the_addon_doesnt_expect(tmp_path):
    proj = make_addon(tmp_path, kiso_pin="9.")
    with pytest.raises(SystemExit, match="expects Kiso 9."):
        bundle.bundle(proj, quiet=True)


def test_the_runtime_never_imports_itself_absolutely():
    bundle.check_relative()


def test_build_packs_the_addon_with_kiso_and_without_local_state(tmp_path):
    proj = make_addon(tmp_path)
    (tmp_path / "meta.json").write_text("{}")
    (tmp_path / "demo" / ".env").write_text("TOKEN=secret")
    (tmp_path / "demo" / ".mypy_cache").mkdir()
    (tmp_path / "demo" / ".mypy_cache" / "state.json").write_text("{}")
    out = build.build(proj)
    assert out.name == "demo-1.2.3.ankiaddon" and out.with_name(out.name + ".sha256").is_file()
    names = zipfile.ZipFile(out).namelist()
    assert {"__init__.py", "manifest.json", "config.json", "demo/__init__.py", "demo/_kiso/hooks.py"} <= set(names)
    assert not any("__pycache__" in n or n == "meta.json" or "/." in n for n in names)
    first = out.read_bytes()
    assert build.build(proj).read_bytes() == first
    packed = json.loads(zipfile.ZipFile(out).read("manifest.json"))
    assert packed == {"package": "demo", "name": "Demo", "human_version": "1.2.3"}
    assert "human_version" not in json.loads((tmp_path / "manifest.json").read_text())


def test_sync_marks_the_version_in_the_copy_s_manifest(tmp_path):
    (tmp_path / "src").mkdir()
    proj = make_addon(tmp_path / "src")
    dest = tmp_path / "addons21" / "demo"
    sync.sync(proj, dest)
    assert json.loads((dest / "manifest.json").read_text())["human_version"] == "1.2.3"


def test_sync_takes_away_a_module_deleted_from_the_package(tmp_path):
    (tmp_path / "src").mkdir()
    proj = make_addon(tmp_path / "src")
    dest = tmp_path / "addons21" / "demo"
    (proj.package_dir / "old.py").write_text("")
    sync.sync(proj, dest)
    assert (dest / "demo" / "old.py").exists()
    (proj.package_dir / "old.py").unlink()
    sync.sync(proj, dest)
    assert not (dest / "demo" / "old.py").exists()


def test_sync_goes_where_kiso_addon_dir_says(tmp_path, monkeypatch):
    proj = make_addon(tmp_path)
    monkeypatch.setattr(sync.glob, "glob", lambda _pattern: [])
    monkeypatch.setattr(sync.os.path, "expanduser", lambda _path: str(tmp_path / "none"))
    monkeypatch.setattr(sync.os.path, "expandvars", lambda _path: str(tmp_path / "none"))
    monkeypatch.setenv("KISO_ADDON_DIR", str(tmp_path / "mine"))
    assert sync.default_dest(proj) == tmp_path / "mine"
    monkeypatch.delenv("KISO_ADDON_DIR")
    assert sync.default_dest(proj) is None


def test_sync_keeps_the_dev_copys_settings_and_user_files(tmp_path):
    (tmp_path / "src").mkdir()
    proj = make_addon(tmp_path / "src")
    dest = tmp_path / "addons21" / "demo"
    (dest / "user_files").mkdir(parents=True)
    (dest / "user_files" / "notes.txt").write_text("mine")
    meta = {"name": "Demo", "disabled": True, "config": {"size": 7}, "future": {"tags": ["a"]}}
    (dest / "meta.json").write_text(json.dumps(meta))
    sync.sync(proj, dest)
    assert json.loads((dest / "meta.json").read_text()) == {**meta, "name": "Demo (dev)"}
    assert not (proj.root / "meta.json").exists()
    assert (dest / "user_files" / "notes.txt").read_text() == "mine"


def test_sync_never_replaces_user_files_the_project_ships(tmp_path):
    proj = make_addon(tmp_path / "src", extra='include = ["user_files"]\n')
    (proj.root / "user_files").mkdir()
    (proj.root / "user_files" / "README.txt").write_text("Your files go here.")
    dest = tmp_path / "addons21" / "demo"
    sync.sync(proj, dest)
    assert (dest / "user_files" / "README.txt").is_file()
    (dest / "user_files" / "notes.txt").write_text("mine")
    sync.sync(proj, dest)
    assert (dest / "user_files" / "notes.txt").read_text() == "mine"


def test_root_files_in_a_folder_are_copied_too(tmp_path):
    from kiso_dev import harness

    proj = make_addon(tmp_path / "src")
    proj.root_files.append("docs/config.md")
    (proj.root / "docs").mkdir()
    (proj.root / "docs" / "config.md").write_text("")
    sync.sync(proj, tmp_path / "synced")
    assert (tmp_path / "synced" / "docs" / "config.md").is_file()
    assert (harness.install_copy(proj, tmp_path / "addons21") / "docs" / "config.md").is_file()


def test_a_failed_write_keeps_the_dev_copys_settings(tmp_path, monkeypatch):
    proj = make_addon(tmp_path)
    meta = tmp_path / "meta.json"
    meta.write_text('{"config": {"size": 7}}')
    write = Path.write_text

    def disk_full(path, text, **kwargs):
        write(path, text[:5], **kwargs)
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", disk_full)
        with pytest.raises(OSError, match="disk full"):
            sync._name_dev_copy(proj, tmp_path)
    assert json.loads(meta.read_text()) == {"config": {"size": 7}}
    sync._name_dev_copy(proj, tmp_path)
    assert json.loads(meta.read_text()) == {"config": {"size": 7}, "name": "Demo (dev)"}


def test_sync_copies_an_include_folder_when_its_contents_differ(tmp_path):
    (tmp_path / "src").mkdir()
    proj = make_addon(tmp_path / "src", extra='include = ["lib"]\n')
    source = proj.root / "lib" / "example.py"
    source.parent.mkdir()
    source.write_text("VERSION = 1\n")
    dest = tmp_path / "addons21" / "demo"
    installed = dest / "lib" / "example.py"
    sync.sync(proj, dest)
    times = (source.stat().st_atime, source.stat().st_mtime)
    source.write_text("VERSION = 2\n")
    os.utime(source, times)
    sync.sync(proj, dest)
    assert installed.read_text() == "VERSION = 2\n"

    cached = installed.parent / "__pycache__" / "example.pyc"
    cached.parent.mkdir()
    cached.write_bytes(b"")
    os.utime(source, (times[0], times[1] + 60))
    sync.sync(proj, dest)
    assert cached.exists(), "an unchanged folder was copied again"


def test_watch_outlives_a_root_file_that_goes_away_or_is_half_edited(tmp_path, monkeypatch, capsys):
    proj = make_addon(tmp_path)
    manifest = (tmp_path / "manifest.json").read_text()
    steps = iter([(tmp_path / "config.json").unlink, (tmp_path / "manifest.json").unlink,
                  lambda: (tmp_path / "manifest.json").write_text("{"), lambda: (tmp_path / "manifest.json").write_text(manifest)])

    def next_step(_seconds):
        step = next(steps, None)
        if step is None:
            raise KeyboardInterrupt
        step()

    monkeypatch.setattr(sync.time, "sleep", next_step)
    sync.watch(proj, tmp_path / "installed")
    lines = [line.split()[0:2] for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert [line[0] for line in lines] == ["synced", "not", "not", "synced"], lines


def test_watch_syncs_a_renamed_module(tmp_path, monkeypatch):
    proj = make_addon(tmp_path / "src")
    old, new = proj.package_dir / "old.py", proj.package_dir / "new.py"
    old.write_text("")
    os.utime(old, (1, 1))
    dest = tmp_path / "installed"
    steps = iter([lambda: old.rename(new)])

    def next_step(_seconds):
        step = next(steps, None)
        if step is None:
            raise KeyboardInterrupt
        step()

    monkeypatch.setattr(sync.time, "sleep", next_step)
    sync.watch(proj, dest)
    assert (dest / "demo" / "new.py").exists()


def test_info_names_the_build_file(tmp_path, monkeypatch, capsys):
    proj = make_addon(tmp_path)
    assert release.info(proj) == {"folder": "demo", "package": "demo", "version": "1.2.3",
                                  "artifact": "dist/demo-1.2.3.ankiaddon", "vendor": ""}
    monkeypatch.chdir(tmp_path)
    cli.main(["info"])
    assert "version=1.2.3\nartifact=dist/demo-1.2.3.ankiaddon" in capsys.readouterr().out


def test_a_release_tag_must_be_the_projects_version(tmp_path):
    proj = make_addon(tmp_path)
    assert release.check_tag(proj, "v1.2.3") == "1.2.3"
    with pytest.raises(SystemExit, match="doesn't match"):
        release.check_tag(proj, "v1.2.4")
    for bad in ("1.2.3", "v1.2", "v01.2.3", "v1.2.3-rc1"):
        with pytest.raises(SystemExit, match="isn't a version"):
            release.check_tag(proj, bad)


def make_vendoring_addon(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "vendor.py").write_text(
        "from pathlib import Path\n"
        "Path('lib/shared').mkdir(parents=True, exist_ok=True)\n"
        "Path('lib/shared/vendored.py').write_text('VERSION = 1\\n')\n")
    return make_addon(tmp_path, extra=f"include = [\"lib\"]\nbefore_build = '\"{sys.executable}\" vendor.py'\n")


def test_include_and_before_build_come_from_pyproject(tmp_path):
    proj = make_vendoring_addon(tmp_path / "vendoring")
    assert proj.include == ["lib"] and proj.include_dirs == [tmp_path / "vendoring" / "lib"]
    assert proj.before_build.endswith("vendor.py")
    plain = make_addon(tmp_path)
    assert plain.include == [] and plain.before_build == ""


def test_build_runs_before_build_then_packs_the_included_folders(tmp_path):
    proj = make_vendoring_addon(tmp_path)
    names = zipfile.ZipFile(build.build(proj)).namelist()
    assert "lib/shared/vendored.py" in names and "demo/_kiso/hooks.py" in names


def test_a_failing_before_build_stops_the_build(tmp_path):
    proj = make_addon(tmp_path, extra=f"before_build = '\"{sys.executable}\" -c \"raise SystemExit(3)\"'\n")
    with pytest.raises(SystemExit, match="before_build failed"):
        build.build(proj)
    assert not (tmp_path / "dist" / "demo-1.2.3.ankiaddon").exists()


def test_sync_copies_an_included_folder_only_when_it_changed(tmp_path):
    proj = make_vendoring_addon(tmp_path / "src")
    build.build(proj)
    dest = tmp_path / "addons21" / "demo"
    sync.sync(proj, dest)
    assert (dest / "lib" / "shared" / "vendored.py").read_text() == "VERSION = 1\n"
    first = (dest / "lib").stat().st_ino
    sync.sync(proj, dest)
    assert (dest / "lib").stat().st_ino == first
    for p in (dest / "lib").rglob("*"):                   # a Windows drive from WSL keeps whole seconds
        os.utime(p, (int(p.stat().st_mtime), int(p.stat().st_mtime)))
    sync.sync(proj, dest)
    assert (dest / "lib").stat().st_ino == first
    src = proj.root / "lib" / "shared" / "vendored.py"
    src.write_text("VERSION = 2\n")
    os.utime(src, (src.stat().st_atime, src.stat().st_mtime + 10))
    sync.sync(proj, dest, include=False)
    assert (dest / "lib" / "shared" / "vendored.py").read_text() == "VERSION = 1\n"
    sync.sync(proj, dest)
    assert (dest / "lib" / "shared" / "vendored.py").read_text() == "VERSION = 2\n"


def test_the_harness_installs_the_included_folders_too(tmp_path):
    from kiso_dev import harness

    proj = make_vendoring_addon(tmp_path / "src")
    build.build(proj)
    dest = harness.install_copy(proj, tmp_path / "addons21")
    assert (dest / "lib" / "shared" / "vendored.py").is_file() and (dest / "demo" / "__init__.py").is_file()


def test_strict_mode_fails_only_on_the_add_ons_own_deprecated_calls(monkeypatch):
    import anki._legacy

    from kiso_dev import notices

    monkeypatch.setattr(notices, "notices", [])
    notices.install(lambda: "here")
    warn = anki._legacy.print_deprecation_warning

    def deprecated():
        warn("old() is deprecated")

    deprecated()
    inside = {"deprecated": deprecated}
    anki_dir = Path(anki._legacy.__file__).parent
    exec(compile("def legacy():\n    deprecated()\n", str(anki_dir / "importing" / "anki2.py"), "exec"), inside)
    inside["legacy"]()
    assert [n[2] for n in notices.notices] == [False, True]
    assert notices.failing() == notices.notices[:1]
    assert notices.describe(notices.notices[1]) == "here: old() is deprecated (raised inside Anki)"


@pytest.mark.parametrize("strict", ["0", "1"])
def test_strict_mode_fails_an_add_ons_pytest_run(tmp_path, strict):
    make_addon(tmp_path)
    (tmp_path / "test_old_call.py").write_text(
        "import anki._legacy\n\ndef old():\n    anki._legacy.print_deprecation_warning('old() is deprecated')\n\n"
        "def test_ok():\n    old()\n")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)], cwd=tmp_path,
                            capture_output=True, text=True, env={**os.environ, "KISO_STRICT_ANKI_NOTICES": strict})
    assert "1 passed" in result.stdout and "old() is deprecated" in result.stdout, result.stdout + result.stderr
    assert result.returncode == int(strict)


@pytest.mark.parametrize("folder", ["src/kiso", "src/kiso_dev", "tests", "checks", "tools"])
def test_ruffs_settings_leave_no_code_out(folder):
    result = subprocess.run([sys.executable, "-m", "ruff", "check", "--force-exclude", "--stdin-filename", f"{folder}/x.py", "-"],
                            cwd=Path(__file__).resolve().parents[1], input="print(mispelled)\n", capture_output=True, text=True)
    assert result.returncode == 1 and "F821" in result.stdout, result.stdout + result.stderr


def test_pytest_bundles_kiso_before_the_add_ons_conftest_imports_it(tmp_path):
    # A fresh checkout has no _kiso (nor lib/shared) until pytest starts, and pytest imports the
    # add-on's conftest.py before pytest_configure.
    make_addon(tmp_path)
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\n"
        "from demo._kiso import hooks  # noqa: F401  (needs the bundle)\n")
    (tests / "test_ok.py").write_text("def test_ok():\n    pass\n")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tests)],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_pytest_bundles_kiso_without_anki_installed(tmp_path):
    make_addon(tmp_path)
    (tmp_path / "test_ok.py").write_text("from demo._kiso import hooks\n\n\ndef test_ok():\n    assert hooks.guard\n")
    (tmp_path / "no_anki").mkdir()
    (tmp_path / "no_anki" / "anki.py").write_text("raise ImportError('not installed')\n")
    (tmp_path / "__init__.py").unlink()
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)], cwd=tmp_path,
                            capture_output=True, text=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(
                                [str(tmp_path / "no_anki"), str(tmp_path), os.environ.get("PYTHONPATH", "")])})
    assert result.returncode == 0, result.stdout + result.stderr


def test_shots_ask_only_a_dev_copy_and_keep_the_last_runs(tmp_path):
    with pytest.raises(SystemExit, match="dev copy"):
        shots.request(tmp_path)
    (tmp_path / "DEV_WATCH").touch()
    for n in range(6):
        (tmp_path / "kiso_shots" / f"2026-0{n}").mkdir(parents=True)
    out = shots.request(tmp_path, narrow=640, run_id="2026-09")
    assert json.loads((tmp_path / "DEV_SHOTS").read_text()) == {"id": "2026-09", "narrow": 640}
    assert out == tmp_path / "kiso_shots" / "2026-09"
    assert sorted(p.name for p in (tmp_path / "kiso_shots").iterdir()) == ["2026-02", "2026-03", "2026-04", "2026-05"]
    shots.request(tmp_path, run_id="t", tour="readme", size=(1100, 780))
    assert json.loads((tmp_path / "DEV_SHOTS").read_text()) == {"id": "t", "narrow": 800, "tour": "readme",
                                                               "size": [1100, 780]}


def test_shots_wait_for_done_or_say_anki_never_picked_them_up(tmp_path):
    (tmp_path / "DEV_WATCH").touch()
    out = shots.request(tmp_path, run_id="r")
    now = [0.0]
    def sleep(s):
        now[0] += s
        if now[0] >= 2:
            (tmp_path / "DEV_SHOTS").unlink(missing_ok=True)
            out.mkdir(parents=True, exist_ok=True)
            (out / "done.json").write_text('{"files": ["a.png"], "errors": []}')
    assert shots.wait(tmp_path, out, sleep=sleep, clock=lambda: now[0]) == {"files": ["a.png"], "errors": []}
    out = shots.request(tmp_path, run_id="s")
    now[0] = 0.0
    with pytest.raises(SystemExit, match="didn't pick up"):
        shots.wait(tmp_path, out, pickup=1, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
    assert not (tmp_path / "DEV_SHOTS").exists()

    def stopped(_seconds):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        shots.wait(tmp_path, shots.request(tmp_path, run_id="t"), sleep=stopped)
    assert not (tmp_path / "DEV_SHOTS").exists()

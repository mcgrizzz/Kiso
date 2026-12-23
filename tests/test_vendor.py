import json
import sys
import types
import zipfile

import pytest

from kiso import vendor as runtime
from kiso_dev import build, cli, project, vendor


def make_addon(tmp_path, kiso_extra='vendor = "requirements.lock.txt"\n', pins="example==1.0\n"):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nversion = "1.2.3"\nrequires-python = ">=3.10"\n[tool.kiso]\npackage = "demo"\n'
        'root_files = ["__init__.py", "manifest.json"]\n' + kiso_extra)
    (tmp_path / "manifest.json").write_text(json.dumps({"package": "demo", "name": "Demo"}))
    (tmp_path / "__init__.py").write_text("")
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "__init__.py").write_text("")
    (tmp_path / "requirements.lock.txt").write_text("# pinned\n" + pins)
    return project.find(tmp_path)


def wheel(cache, name="example", version="1.0", tag="py3-none-any", files=None):
    cache.mkdir(exist_ok=True)
    path = cache / f"{name}-{version}-{tag}.whl"
    with zipfile.ZipFile(path, "w") as zf:
        for member, content in (files or {
            f"{name}.py": "VERSION = '1.0'\n",
            f"{name}-{version}.dist-info/METADATA": "metadata",
            f"{name}-{version}.dist-info/RECORD": "record",
            f"{name}-{version}.dist-info/LICENSE": "licence text",
            f"{name}-{version}.dist-info/licenses/third-party.txt": "third party",
            f"{name}-{version}.data/purelib/extra.py": "# purelib\n",
        }).items():
            zf.writestr(member, content)
    return path


def test_the_vendor_settings_come_from_pyproject(tmp_path):
    proj = make_addon(tmp_path)
    assert (proj.vendor, proj.vendor_python) == ("requirements.lock.txt", "3.10")
    assert proj.vendor_dir == tmp_path / "lib" / "shared" and proj.include_dirs == [tmp_path / "lib"]


def test_vendoring_unpacks_the_pinned_wheels_with_their_licences(tmp_path):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache)
    wheel(proj.wheel_cache, version="0.9")
    vendor.vendor(proj, offline=True)
    shared = proj.vendor_dir
    assert (shared / "example.py").is_file() and (shared / "extra.py").is_file()
    assert (shared / "example-1.0.dist-info" / "LICENSE").read_text() == "licence text"
    assert (shared / "example-1.0.dist-info" / "licenses" / "third-party.txt").is_file()
    assert not (shared / "example-1.0.dist-info" / "METADATA").exists()
    [entry] = json.loads(proj.vendor_manifest.read_text())
    assert (entry["name"], entry["version"], entry["wheel"]) == ("example", "1.0", "example-1.0-py3-none-any.whl")
    assert vendor.current(proj) and not vendor.ensure(proj)
    (tmp_path / "requirements.lock.txt").write_text("example==0.9\n")
    assert not vendor.current(proj)


def test_a_packages_own_data_and_dist_info_folders_are_kept(tmp_path):
    proj = make_addon(tmp_path)
    inner = {"example/__init__.py": "", "example/test.data/table.txt": "t", "example/_vendor/x-1.dist-info/METADATA": "m"}
    wheel(proj.wheel_cache, files={**inner, "example-1.0.dist-info/METADATA": "m", "example-1.0.data/scripts/run": "s"})
    vendor.vendor(proj, offline=True)
    assert {p.relative_to(proj.vendor_dir).as_posix() for p in proj.vendor_dir.rglob("*") if p.is_file()} == set(inner)


def test_a_manifest_an_earlier_kiso_wrote_is_still_current(tmp_path):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache)
    vendor.vendor(proj, offline=True)
    proj.vendor_manifest.write_text(   # written by ed4fad1
        '[\n  {\n    "name": "example",\n    "version": "1.0",\n    "wheel": "example-1.0-py3-none-any.whl",\n'
        '    "sha256": "0"\n  }\n]\n')
    assert vendor.current(proj)


def test_a_missing_vendored_file_is_put_back(tmp_path, monkeypatch):
    proj = make_addon(tmp_path)
    cached = wheel(proj.wheel_cache)
    monkeypatch.setattr(vendor, "download", lambda project: None)
    vendor.vendor(proj)
    for name in ("example.py", "extra.py", "example-1.0.dist-info/LICENSE"):
        (proj.vendor_dir / name).unlink()
        assert vendor.ensure(proj) and (proj.vendor_dir / name).is_file(), name
        assert not vendor.ensure(proj)
    (proj.vendor_dir / "example.py").write_text("edited")
    assert not vendor.ensure(proj)
    cached.unlink()
    assert not vendor.ensure(proj), "without the wheel there is nothing to compare with"


def test_an_interrupted_vendoring_starts_over(tmp_path, monkeypatch):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache)
    vendor.vendor(proj, offline=True)

    unpack = vendor.unpack

    def interrupted(wheel, dest):
        unpack(wheel, dest)
        (dest / "example.py").write_text("VERS")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(vendor, "unpack", interrupted)
        with pytest.raises(KeyboardInterrupt):
            vendor.vendor(proj, offline=True)
    assert not vendor.current(proj)
    vendor.vendor(proj, offline=True)
    proj.vendor_manifest.write_text('[{"name"')
    assert not vendor.current(proj)


def test_only_pure_wheels_and_exact_pins_are_vendored(tmp_path):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache, tag="cp310-cp310-win_amd64")
    with pytest.raises(SystemExit, match="No cached wheel|isn't a pure-Python wheel"):
        vendor.vendor(proj, offline=True)
    (proj.wheel_cache / "example-1.0-cp310-cp310-win_amd64.whl").unlink()
    wheel(proj.wheel_cache, files={"example/_speedups.so": "binary", "example/__init__.py": ""})
    with pytest.raises(SystemExit, match="Compiled files"):
        vendor.vendor(proj, offline=True)
    (tmp_path / "requirements.lock.txt").write_text("example>=1.0\n")
    with pytest.raises(SystemExit, match="not an exact pin"):
        vendor.vendor(proj, offline=True)


def test_a_vendoring_build_ships_lib_and_its_manifest(tmp_path):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache)
    names = zipfile.ZipFile(build.build(proj, offline=True)).namelist()
    assert {"lib/shared/example.py", "lib/vendor_manifest.json", "demo/_kiso/vendor.py"} <= set(names)


def test_no_build_ships_compiled_files(tmp_path):
    proj = make_addon(tmp_path, kiso_extra="")
    (tmp_path / "demo" / "_native.pyd").write_bytes(b"binary")
    with pytest.raises(SystemExit, match="_native.pyd"):
        build.build(proj)



@pytest.fixture()
def world(tmp_path):
    shared = tmp_path / "addon" / "lib" / "shared"
    for pkg, version in (("pydantic", "1.10.22"), ("fastapi", "0.125.0"), ("attrs", "25.1.0")):
        (shared / pkg).mkdir(parents=True)
        (shared / f"{pkg}-{version}.dist-info").mkdir()
    addons, anki = tmp_path / "addons21", tmp_path / "anki_bundle"

    def module(where, version):
        m = types.ModuleType("m")
        m.__file__ = str(where / "__init__.py")
        m.__version__ = version
        return m
    return shared, addons, anki, module


def test_add_to_path_puts_lib_shared_first(world, monkeypatch):
    shared, *_ = world
    monkeypatch.setattr("sys.path", ["elsewhere"])
    assert runtime.add_to_path(shared.parent.parent) == shared
    assert sys.path[0] == str(shared)


def test_a_critical_library_at_another_version_blocks(world):
    shared, addons, anki, module = world
    modules = {"pydantic": module(addons / "1234" / "vendor" / "pydantic", "2.9.0")}
    [clash] = runtime.find_clashes(shared, critical=("pydantic",), roots=[str(anki)], modules=modules)
    assert (clash.name, clash.version, clash.bundled, clash.blocks) == ("pydantic", "2.9.0", "1.10.22", True)


def test_a_library_without_a_licence_file_still_has_a_version(tmp_path):
    proj = make_addon(tmp_path)
    wheel(proj.wheel_cache, files={"example.py": "", "example-1.0.dist-info/METADATA": "metadata"})
    vendor.vendor(proj, offline=True)
    loaded = types.SimpleNamespace(__file__="/addons21/1234/example.py", __version__="1.0")
    [clash] = runtime.find_clashes(proj.vendor_dir, critical=("example",), roots=[], modules={"example": loaded})
    assert clash.bundled == "1.0" and not clash.blocks


def test_same_versions_other_libraries_and_ankis_own_copies_do_not_block(world):
    shared, addons, anki, module = world
    modules = {
        "fastapi": module(addons / "1234" / "fastapi", "0.125.0"),
        "attrs": module(addons / "1234" / "attrs", "21.0.0"),
        "pydantic": module(anki / "pydantic", "2.9.0"),
    }
    clashes = runtime.find_clashes(shared, ["fastapi", "pydantic"], [str(anki)], modules)
    assert {c.name for c in clashes} == {"fastapi", "attrs"} and not any(c.blocks for c in clashes)
    assert runtime.find_clashes(shared, [], [str(anki)], {"pydantic": module(shared / "pydantic", "1.10.22")}) == []


def test_a_library_installed_with_anki_is_not_a_clash(tmp_path):
    import aqt.mediasrv  # noqa: F401  (loads waitress, one of Anki's own libraries)

    (tmp_path / "waitress").mkdir()
    assert "waitress" in sys.modules and runtime.find_clashes(tmp_path, ["waitress"]) == []
    [clash] = runtime.find_clashes(tmp_path, ["waitress"], roots=[])
    assert clash.name == "waitress"


def test_ankis_own_copies_do_not_clash_behind_a_linked_folder(world, tmp_path, monkeypatch):
    shared, _, _, module = world
    (tmp_path / "var" / "site" / "aqt").mkdir(parents=True)
    try:
        (tmp_path / "home").symlink_to(tmp_path / "var", target_is_directory=True)   # /home on Fedora Silverblue
    except OSError:
        pytest.skip("Windows makes links only for developers")
    site = tmp_path / "home" / "site"
    for name in ("anki", "aqt"):
        monkeypatch.setitem(sys.modules, name, module(site / name, "26.8"))
    assert runtime.find_clashes(shared, ["pydantic"], modules={"pydantic": module(site / "pydantic", "2.9.0")}) == []


def test_the_refusal_names_the_add_on(world, tmp_path):
    _, addons, _, _ = world
    file = str(addons / "1234" / "vendor" / "pydantic" / "__init__.py")
    assert runtime.addon_folder(file, str(addons)) == "1234"
    assert runtime.addon_folder(str(tmp_path / "elsewhere.py"), str(addons)) is None
    message = runtime.refusal("Demo", [runtime.Clash("pydantic", file, "2.9.0", "1.10.22", True)],
                              lambda f: "Other Add-on")
    assert message.startswith("Demo did not start")
    assert "pydantic (version 2.9.0, from the add-on “Other Add-on”; Demo needs 1.10.22)" in message


def test_the_audit_command_exits_with_pip_audits_result(tmp_path, monkeypatch):
    make_addon(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(vendor.subprocess, "run", lambda cmd: types.SimpleNamespace(returncode=1))
    with pytest.raises(SystemExit) as stopped:
        cli.main(["audit"])
    assert stopped.value.code == 1

"""Tests for packages/optional/pack-wave2.py catalog integrity."""

import importlib.util
from pathlib import Path


def _load_pack_wave2():
    path = Path(__file__).resolve().parents[1] / "packages/optional/pack-wave2.py"
    spec = importlib.util.spec_from_file_location("pack_wave2", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_wave2_catalog_unique_and_complete():
    mod = _load_pack_wave2()
    pkg_names = [entry[0] for entry in mod.WAVE2_PACKAGES]
    grp_names = [entry[0] for entry in mod.WAVE2_GROUPS]

    assert len(pkg_names) == len(set(pkg_names)), "Duplicate package names in WAVE2_PACKAGES"
    assert len(grp_names) == len(set(grp_names)), "Duplicate group names in WAVE2_GROUPS"
    assert set(pkg_names).isdisjoint(grp_names), "Overlap between package and group names"

    for name, version, desc, license_id, deps, ldconfig in mod.WAVE2_PACKAGES:
        assert name and version and desc and license_id
        assert isinstance(deps, list)
        assert isinstance(ldconfig, bool)

    pkg_set = set(pkg_names)
    for gname, gdesc, gdeps in mod.WAVE2_GROUPS:
        assert gname.startswith("furrbyte-")
        assert gdesc
        assert gdeps
        for dep in gdeps:
            assert dep in pkg_set, f"Group {gname} references unknown Wave 2 package {dep}"


def test_discover_etc_configs(tmp_path: Path):
    mod = _load_pack_wave2()
    etc = tmp_path / "etc" / "demo"
    etc.mkdir(parents=True)
    (etc / "a.conf").write_text("ok=1\n", encoding="utf-8")
    (etc / "link.conf").symlink_to("a.conf")
    (tmp_path / "usr").mkdir()
    (tmp_path / "usr" / "ignored").write_text("x", encoding="utf-8")

    assert mod.discover_etc_configs(tmp_path) == ["etc/demo/a.conf"]

"""Tests for packages/optional/pack-wave3.py catalog integrity."""

import importlib.util
from pathlib import Path


def _load(rel_path: str, name: str):
    path = Path(__file__).resolve().parents[1] / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_wave3_catalog_unique_complete_and_disjoint_from_wave2():
    w2 = _load("packages/optional/pack-wave2.py", "pack_wave2")
    w3 = _load("packages/optional/pack-wave3.py", "pack_wave3")

    w2_names = {entry[0] for entry in w2.WAVE2_PACKAGES} | {entry[0] for entry in w2.WAVE2_GROUPS}
    pkg_names = [entry[0] for entry in w3.WAVE3_PACKAGES]
    grp_names = [entry[0] for entry in w3.WAVE3_GROUPS]

    assert len(pkg_names) == len(set(pkg_names)), "Duplicate package names in WAVE3_PACKAGES"
    assert len(grp_names) == len(set(grp_names)), "Duplicate group names in WAVE3_GROUPS"
    assert set(pkg_names).isdisjoint(grp_names), "Overlap between Wave 3 packages and groups"
    assert (set(pkg_names) | set(grp_names)).isdisjoint(w2_names), "Wave 3 overlaps Wave 2"

    for name, version, desc, license_id, deps, ldconfig in w3.WAVE3_PACKAGES:
        assert name and version and desc and license_id
        assert isinstance(deps, list)
        assert isinstance(ldconfig, bool)

    pkg_set = set(pkg_names)
    for gname, gdesc, gdeps in w3.WAVE3_GROUPS:
        assert gname.startswith("furrbyte-")
        assert gdesc
        assert gdeps
        for dep in gdeps:
            assert dep in pkg_set, f"Group {gname} references unknown Wave 3 package {dep}"


def test_wave3_discover_etc_configs(tmp_path: Path):
    w3 = _load("packages/optional/pack-wave3.py", "pack_wave3")
    etc = tmp_path / "etc" / "nginx"
    etc.mkdir(parents=True)
    (etc / "nginx.conf").write_text("events {}\n", encoding="utf-8")
    (etc / "link.conf").symlink_to("nginx.conf")
    assert w3.discover_etc_configs(tmp_path) == ["etc/nginx/nginx.conf"]

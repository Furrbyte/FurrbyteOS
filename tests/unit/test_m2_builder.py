"""Unit tests for Furrbyte M2 minimal package build pipeline."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from furrbyte_build.m2_builder import (
    DEFAULT_HARDENING_CFLAGS,
    DEFAULT_HARDENING_CXXFLAGS,
    DEFAULT_HARDENING_LDFLAGS,
    _M2_SANDBOX_SCRIPT,
    build_m2_sandbox_command,
    build_package,
    compare_m2_manifests,
    compute_m2_cache_key,
    generate_staging_manifest,
    load_package_recipe,
)
from furrbyte_build.verify import compute_sha256

REAL_REPO = Path(__file__).resolve().parents[2]
REAL_GZIP_RECIPE = REAL_REPO / "packages" / "core" / "gzip" / "recipe.toml"
REAL_KEYRINGS = REAL_REPO / "bootstrap" / "manifests" / "keyrings"


@pytest.mark.skipif(not os.environ.get("FURRBYTE_QA_ROOTFS"), reason="requires rootless Podman mounts")
def test_dependency_layers_shadow_base_without_modifying_it(tmp_path: Path) -> None:
    base, first, second = [tmp_path / name for name in ("base", "first", "second")]
    for path in (base, first, second):
        path.mkdir()
    (base / "library").write_text("bootstrap")
    (first / "library").write_text("rebuilt")
    (second / "header").write_text("consumer header")
    program = """
import errno, sys
from pathlib import Path
from furrbyte_build.batch import dependency_root
base, first, second = map(Path, sys.argv[1:])
with dependency_root(base, [first, second], base.parent) as root:
    assert (root / "library").read_text() == "rebuilt"
    assert (root / "header").read_text() == "consumer header"
    try:
        (root / "library").write_text("changed")
    except OSError as exc:
        assert exc.errno == errno.EROFS
    else:
        raise AssertionError("writable dependency layer")
assert not root.exists()
"""
    subprocess.run(["podman", "unshare", "unshare", "--mount", "--propagation", "private",
                    "python3", "-c", program, str(base), str(first), str(second)], check=True,
                   env={**os.environ, "PYTHONPATH": str(REAL_REPO / "build/engine")})
    assert (base / "library").read_text() == "bootstrap"
    assert not (base / "header").exists()


def _make_demo_workspace_and_lock(tmp_path: Path, *, corrupt_source: bool = False) -> tuple[Path, Path, Path, Path]:
    ws = tmp_path / "ws"
    for sub in ("sources", "rootfs", "work", "artifacts", "logs", "cache"):
        (ws / sub).mkdir(parents=True, exist_ok=True)

    rootfs = ws / "work" / "rootfs-m2-base"
    (rootfs / "usr" / "bin").mkdir(parents=True)
    (rootfs / "usr" / "lib").mkdir(parents=True)
    for exe in ("bash", "gcc", "make", "sed"):
        (rootfs / "usr" / "bin" / exe).write_text("#!/bin/sh\n", encoding="utf-8")
    (rootfs / "usr" / "lib" / "libc.so.6").write_text("libc", encoding="utf-8")

    src_file = ws / "sources" / "demo-1.0.tar.xz"
    src_file.write_bytes(b"real-upstream-archive-bytes")
    real_sha = compute_sha256(src_file)
    if corrupt_source:
        src_file.write_bytes(b"tampered-corrupted-bytes")

    lock_path = tmp_path / "sources.lock"
    lock_path.write_text(
        f"""schema_version = 1

[[sources]]
id = "demo"
name = "demo"
version = "1.0"
filename = "demo-1.0.tar.xz"
urls = ["https://example.org/demo-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "{real_sha}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/demo-1.0.tar.xz"
gpg_fingerprint = ""
provenance_verified_at = "2026-12-02"
notes = "unit test fixture"
""",
        encoding="utf-8",
        newline="\n",
    )

    recipe_dir = tmp_path / "recipes" / "demo"
    recipe_dir.mkdir(parents=True)
    (recipe_dir / "build.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8", newline="\n")
    recipe_path = recipe_dir / "recipe.toml"
    recipe_path.write_text(
        """schema_version = 1

[package]
name = "demo"
version = "1.0"
release = 1
arch = "x86_64"
license = "MIT"
description = "Demo M2 fixture"

[inputs]
sources = ["demo"]
patches = []

[dependencies]
build = ["bash", "gcc", "make", "sed"]
runtime = ["glibc"]

[build]
script = "build.sh"
phases = ["prepare", "build", "check", "install"]
check_required = true
source_date_epoch = 1744156800
default_owner = "root"
default_group = "root"
default_uid = 0
default_gid = 0

[verification]
expected_files = ["usr/bin/demo"]
elf_binaries = []
""",
        encoding="utf-8",
        newline="\n",
    )
    return ws, rootfs, lock_path, recipe_path


def test_real_gzip_recipe_and_sandbox_command(tmp_path: Path) -> None:
    recipe = load_package_recipe(REAL_GZIP_RECIPE)
    assert recipe.name == "gzip"
    assert recipe.version == "1.14"
    assert recipe.sources == ["gzip"]
    assert "usr/bin/gzip" in recipe.elf_binaries
    assert recipe.default_uid == 0 and recipe.default_owner == "root"

    cmd = build_m2_sandbox_command(
        rootfs=tmp_path / "rootfs",
        inputs_dir=tmp_path / "inputs",
        build_dir=tmp_path / "build",
        staging_dir=tmp_path / "staging",
        recipe_dir=REAL_GZIP_RECIPE.parent,
        script_name=recipe.script,
        phase="build",
        jobs=8,
        source_date_epoch=recipe.source_date_epoch,
    )
    assert cmd[:7] == ["podman", "unshare", "unshare", "--mount", "--pid", "--net", "--fork"]
    assert DEFAULT_HARDENING_CFLAGS in cmd
    assert DEFAULT_HARDENING_CXXFLAGS in cmd
    assert DEFAULT_HARDENING_LDFLAGS in cmd
    assert "-D_FORTIFY_SOURCE=2" in DEFAULT_HARDENING_CFLAGS
    assert "-fstack-clash-protection" in DEFAULT_HARDENING_CFLAGS
    assert "-fcf-protection=full" in DEFAULT_HARDENING_CFLAGS
    assert "-Wl,-z,relro,-z,now" in DEFAULT_HARDENING_LDFLAGS
    assert 'mount -o remount,ro,bind "$SANDBOX_BASE/$name"' in _M2_SANDBOX_SCRIPT
    assert 'mount -o remount,ro "$SANDBOX_BASE"' in _M2_SANDBOX_SCRIPT
    assert 'mount -o remount,ro,bind "$SANDBOX_BASE/sources"' in _M2_SANDBOX_SCRIPT
    assert 'mount -o remount,ro,bind "$SANDBOX_BASE/recipe"' in _M2_SANDBOX_SCRIPT


@pytest.mark.skipif(not os.environ.get("FURRBYTE_QA_ROOTFS"), reason="requires a native Linux build rootfs and podman")
def test_native_m2_sandbox_mounts_and_network(tmp_path: Path) -> None:
    for folder in ("inputs", "work", "stage", "recipe"):
        (tmp_path / folder).mkdir()
    (tmp_path / "recipe/check.sh").write_text(
        "set -eu\n"
        "for dir in / /recipe /sources /usr; do\n"
        "  findmnt -n -o OPTIONS -T \"$dir\" | tr , '\\n' | grep -Fx ro\n"
        "done\n"
        "test \"$(ls /sys/class/net)\" = lo\n"
        "echo verified > /staging/result\n"
    )
    cmd = build_m2_sandbox_command(
        rootfs=Path(os.environ["FURRBYTE_QA_ROOTFS"]), inputs_dir=tmp_path / "inputs",
        build_dir=tmp_path / "work", staging_dir=tmp_path / "stage", recipe_dir=tmp_path / "recipe",
        script_name="check.sh", phase="build", jobs=1, source_date_epoch=0,
    )
    subprocess.run(cmd, check=True, timeout=60)
    assert (tmp_path / "stage/result").read_text().strip() == "verified"


def test_corrupted_source_fails_closed_before_build(tmp_path: Path) -> None:
    ws, rootfs, lock_path, recipe_path = _make_demo_workspace_and_lock(tmp_path, corrupt_source=True)
    report = build_package(
        recipe_path,
        ws,
        lock_path,
        REAL_KEYRINGS,
        rootfs=rootfs,
        build_id="corrupt-test",
        repo_root=REAL_REPO,
    )
    assert report.passed is False
    assert any("SHA256" in e or "SHA-256" in e or "mismatch" in e.lower() for e in report.errors)
    assert not (ws / "artifacts" / "m2" / "packages" / "demo-1.0-1.x86_64").exists()


def test_invalid_output_path_inside_repo_rejected(tmp_path: Path) -> None:
    ws, rootfs, lock_path, recipe_path = _make_demo_workspace_and_lock(tmp_path)
    report = build_package(
        recipe_path,
        ws,
        lock_path,
        REAL_KEYRINGS,
        rootfs=rootfs,
        output_dir=REAL_REPO / "packages",
        build_id="bad-out",
        repo_root=REAL_REPO,
    )
    assert report.passed is False
    assert any("repository" in e for e in report.errors)


def test_failing_recipe_saves_diagnostics_and_blocks_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, rootfs, lock_path, recipe_path = _make_demo_workspace_and_lock(tmp_path)

    def fake_fail(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        del cmd
        return SimpleNamespace(returncode=2, stdout="compiling...\n", stderr="fatal error: broken recipe\n")

    monkeypatch.setattr("furrbyte_build.m2_builder._run_recipe", fake_fail)
    report = build_package(
        recipe_path,
        ws,
        lock_path,
        REAL_KEYRINGS,
        rootfs=rootfs,
        build_id="fail-recipe",
        repo_root=REAL_REPO,
    )
    assert report.passed is False
    assert report.staging_dir == ""
    assert (Path(report.log_dir) / "prepare.log").is_file()
    assert (Path(report.log_dir) / "error.log").is_file()
    assert not (ws / "artifacts" / "m2" / "packages" / "demo-1.0-1.x86_64").exists()
    assert not (ws / "cache" / "m2" / "demo-1.0-1.x86_64").exists()


def test_incomplete_staging_blocks_publication_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, rootfs, lock_path, recipe_path = _make_demo_workspace_and_lock(tmp_path)

    def fake_ok_empty(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        del cmd
        return SimpleNamespace(returncode=0, stdout="phase ok\n", stderr="")

    monkeypatch.setattr("furrbyte_build.m2_builder._run_recipe", fake_ok_empty)
    report = build_package(
        recipe_path,
        ws,
        lock_path,
        REAL_KEYRINGS,
        rootfs=rootfs,
        build_id="incomplete-staging",
        repo_root=REAL_REPO,
    )
    assert report.passed is False
    assert any("empty" in e.lower() or "missing expected file" in e.lower() for e in report.errors)
    assert not (ws / "artifacts" / "m2" / "packages" / "demo-1.0-1.x86_64").exists()
    assert not (ws / "cache" / "m2" / "demo-1.0-1.x86_64").exists()


def test_cache_key_changes_with_inputs_and_manifest_normalizes_owner(tmp_path: Path) -> None:
    _, _, _, recipe_path = _make_demo_workspace_and_lock(tmp_path)
    recipe = load_package_recipe(recipe_path)
    inputs_a = [{"id": "demo", "sha256": "a" * 64}]
    inputs_b = [{"id": "demo", "sha256": "b" * 64}]
    tc_a = {"digest": "1" * 64}
    tc_b = {"digest": "2" * 64}

    k1 = compute_m2_cache_key(recipe, inputs_a, tc_a, 8)
    k2 = compute_m2_cache_key(recipe, inputs_b, tc_a, 8)
    k3 = compute_m2_cache_key(recipe, inputs_a, tc_b, 8)
    assert k1 != k2
    assert k1 != k3

    stg = tmp_path / "stg"
    (stg / "usr" / "bin").mkdir(parents=True)
    bin_f = stg / "usr" / "bin" / "demo"
    bin_f.write_bytes(b"hello-demo")
    manifest = generate_staging_manifest(stg, recipe)
    assert manifest["ownership_policy"]["independent_of_builder_uid"] is True
    file_entry = next(e for e in manifest["entries"] if e["path"] == "usr/bin/demo")
    assert file_entry["uid"] == 0 and file_entry["gid"] == 0
    assert file_entry["owner"] == "root" and file_entry["group"] == "root"
    assert file_entry["sha256"] == compute_sha256(bin_f)

    m1 = tmp_path / "m1.json"
    m2 = tmp_path / "m2.json"
    m1.write_text(json.dumps(manifest), encoding="utf-8")
    m2.write_text(json.dumps(manifest), encoding="utf-8")
    cmp_res = compare_m2_manifests(m1, m2)
    assert cmp_res["reproducible_bit_for_bit"] is True
    assert cmp_res["sha256_diff_count"] == 0


def test_render_furinfo_toml_matches_libfur_schema() -> None:
    import tomllib
    from furrbyte_build.m2_builder import render_furinfo_toml

    repo_root = Path(__file__).resolve().parents[2]
    recipe = load_package_recipe(repo_root / "packages" / "core" / "gzip" / "recipe.toml")
    rendered = render_furinfo_toml(recipe, include_runtime_deps=True)
    parsed = tomllib.loads(rendered)
    assert parsed["schema_version"] == 1
    assert parsed["name"] == "gzip"
    assert parsed["version"] == "1.14"
    assert parsed["release"] == 1
    assert parsed["architecture"] == "x86_64"
    assert parsed["dependencies"] == ["glibc", "bash"]
    assert parsed["build_epoch"] == 1744156800


def test_resolve_package_dag_real_catalog_missing_and_cycle(tmp_path: Path) -> None:
    from furrbyte_build.m2_builder import resolve_package_dag

    repo_root = Path(__file__).resolve().parents[2]
    res = resolve_package_dag(
        repo_root / "packages",
        known_provided={"glibc", "bash", "gcc", "make", "sed", "zstd"},
    )
    assert res["valid"] is True
    order = res["build_order"]
    assert set(order) >= {"bzip2", "file", "gzip", "xz", "zlib"}
    assert all(order.index(dep) < order.index("file") for dep in ("bzip2", "xz", "zlib"))
    assert res["dependencies"]["file"] == ["bzip2", "xz", "zlib"]
    assert Path(res["recipe_paths"]["file"]).samefile(repo_root / "packages/core/file/recipe.toml")

    # Missing dependency must fail cleanly with explanation
    res_missing = resolve_package_dag(repo_root / "packages", known_provided=set())
    assert res_missing["valid"] is False
    assert any("missing dependency" in e for e in res_missing["errors"])

    # Cycle detection
    for name, dep in (("alpha", "beta"), ("beta", "alpha")):
        pdir = tmp_path / "pkgs" / name
        pdir.mkdir(parents=True)
        (pdir / "build.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        (pdir / "recipe.toml").write_text(
            f'schema_version = 1\n[package]\nname = "{name}"\nversion = "1.0"\nrelease = 1\narch = "x86_64"\n'
            f'license = "MIT"\ndescription = "{name}"\n[inputs]\nsources = ["{name}"]\n'
            f'[dependencies]\nbuild = ["{dep}"]\nruntime = []\n'
            f'[build]\nscript = "build.sh"\nphases = ["prepare","build","install"]\ncheck_required = false\n'
            f'[verification]\nexpected_files = ["usr/bin/{name}"]\n',
            encoding="utf-8",
        )
    cyc = resolve_package_dag(tmp_path / "pkgs")
    assert cyc["valid"] is False
    assert any("Circular dependency" in e for e in cyc["errors"])

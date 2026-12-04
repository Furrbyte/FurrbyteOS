"""Unit tests for furrbyte_build.toolchain orchestration, locks, stamps, and ELF analyzers."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from furrbyte_build.manifest import load_build_plan, load_sources_lock
from furrbyte_build.models import CheckStatus
from furrbyte_build.toolchain import (
    EXPECTED_INTERPRETER,
    SysrootLockError,
    acquire_sysroot_lock,
    analyze_loader_list_output,
    analyze_readelf_output,
    analyze_verbose_compile_log,
    build_step_env,
    build_toolchain,
    compute_step_fingerprint,
)


def _write_minimal_stage0_manifests(tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "repo"
    recipes_dir = repo / "bootstrap" / "recipes" / "m1.2"
    recipes_dir.mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8", newline="\n")
    (recipes_dir / "_common.sh").write_text("#!/usr/bin/env bash\n# common helper\n", encoding="utf-8", newline="\n")

    recipe_names = (
        "01-binutils-pass1.sh",
        "02-gcc-pass1.sh",
        "03-linux-api-headers.sh",
        "04-glibc-bootstrap.sh",
        "05-libstdc++-pass1.sh",
    )
    for fname in recipe_names:
        (recipes_dir / fname).write_text(f"#!/usr/bin/env bash\n# {fname}\n", encoding="utf-8", newline="\n")

    sha_bin = "1" * 64
    sha_gcc = "2" * 64
    sha_gmp = "3" * 64
    sha_mpfr = "4" * 64
    sha_mpc = "5" * 64
    sha_lin = "6" * 64
    sha_gli = "7" * 64
    sha_pat = "8" * 64

    sources_lock = tmp_path / "sources.lock"
    sources_lock.write_text(
        f"""schema_version = 1
[[sources]]
id = "binutils"
name = "binutils"
version = "2.46.0"
filename = "binutils-2.46.0.tar.xz"
urls = ["https://example.org/binutils.tar.xz"]
license = "GPL-3.0-or-later"
verification_status = "pinned"
sha256 = "{sha_bin}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/binutils"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "gcc"
name = "gcc"
version = "15.2.0"
filename = "gcc-15.2.0.tar.xz"
urls = ["https://example.org/gcc.tar.xz"]
license = "GPL-3.0-or-later"
verification_status = "pinned"
sha256 = "{sha_gcc}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/gcc"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "gmp"
name = "gmp"
version = "6.3.0"
filename = "gmp-6.3.0.tar.xz"
urls = ["https://example.org/gmp.tar.xz"]
license = "LGPL-3.0-or-later"
verification_status = "pinned"
sha256 = "{sha_gmp}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/gmp"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "mpfr"
name = "mpfr"
version = "4.2.2"
filename = "mpfr-4.2.2.tar.xz"
urls = ["https://example.org/mpfr.tar.xz"]
license = "LGPL-3.0-or-later"
verification_status = "pinned"
sha256 = "{sha_mpfr}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/mpfr"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "mpc"
name = "mpc"
version = "1.3.1"
filename = "mpc-1.3.1.tar.gz"
urls = ["https://example.org/mpc.tar.gz"]
license = "LGPL-3.0-or-later"
verification_status = "pinned"
sha256 = "{sha_mpc}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/mpc"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "linux"
name = "linux"
version = "6.18.10"
filename = "linux-6.18.10.tar.xz"
urls = ["https://example.org/linux.tar.xz"]
license = "GPL-2.0-only"
verification_status = "pinned"
sha256 = "{sha_lin}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/linux"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "glibc"
name = "glibc"
version = "2.43"
filename = "glibc-2.43.tar.xz"
urls = ["https://example.org/glibc.tar.xz"]
license = "LGPL-2.1-or-later"
verification_status = "pinned"
sha256 = "{sha_gli}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/glibc"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "glibc-fhs-patch"
name = "glibc-fhs-1.patch"
version = "1"
filename = "glibc-fhs-1.patch"
urls = ["https://example.org/glibc.patch"]
license = "LGPL-2.1-or-later"
verification_status = "pinned"
sha256 = "{sha_pat}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/glibc.patch"
provenance_verified_at = "2026-12-02"
""",
        encoding="utf-8",
        newline="\n",
    )

    plan_toml = tmp_path / "plan.toml"
    plan_toml.write_text(
        """schema_version = 1
stages = ["bootstrap-toolchain"]

[[steps]]
id = "binutils-pass1"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["binutils"]
depends_on = []
target = "cross-tools"
recipe_status = "implemented"
description = "binutils"

[[steps]]
id = "gcc-pass1"
stage = "bootstrap-toolchain"
order_hint = 20
sources = ["gcc", "gmp", "mpfr", "mpc"]
depends_on = ["binutils-pass1"]
target = "cross-tools"
recipe_status = "implemented"
description = "gcc"

[[steps]]
id = "linux-api-headers"
stage = "bootstrap-toolchain"
order_hint = 30
sources = ["linux"]
depends_on = []
target = "temp-rootfs"
recipe_status = "implemented"
description = "linux"

[[steps]]
id = "glibc-bootstrap"
stage = "bootstrap-toolchain"
order_hint = 40
sources = ["glibc", "glibc-fhs-patch"]
depends_on = ["gcc-pass1", "linux-api-headers"]
target = "temp-rootfs"
recipe_status = "implemented"
description = "glibc"

[[steps]]
id = "libstdc++-pass1"
stage = "bootstrap-toolchain"
order_hint = 50
sources = ["gcc"]
depends_on = ["glibc-bootstrap"]
target = "temp-rootfs"
recipe_status = "implemented"
description = "libstdc++"
""",
        encoding="utf-8",
        newline="\n",
    )
    return repo, sources_lock, plan_toml


def test_build_step_env_strips_host_poison_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CPATH", "/evil/include")
    monkeypatch.setenv("CPLUS_INCLUDE_PATH", "/evil/c++")
    monkeypatch.setenv("LIBRARY_PATH", "/evil/lib")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/evil/ld")
    monkeypatch.setenv("PKG_CONFIG_PATH", "/evil/pc")

    ws = tmp_path / "ws"
    env = build_step_env(ws, step_build_dir=ws / "build" / "m1.2" / "gcc-pass1", jobs=6)

    for poisoned in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "LD_LIBRARY_PATH", "PKG_CONFIG_PATH"):
        assert poisoned not in env
    assert env["LC_ALL"] == "POSIX"
    assert env["TMPDIR"] == str(ws.resolve() / "tmp")
    assert env["LFS"] == str(ws.resolve() / "rootfs")
    assert env["LFS_TGT"] == "x86_64-furrbyte-linux-gnu"
    assert env["FURRBYTE_TOOLS"] == str(ws.resolve() / "rootfs" / "tools")
    assert env["PATH"] == f"{ws.resolve() / 'rootfs' / 'tools' / 'bin'}:/usr/bin:/bin"
    assert env["MAKEFLAGS"] == "-j6"


def test_compute_step_fingerprint_changes_on_upstream_input_or_recipe(tmp_path: Path) -> None:
    _, sources_lock, plan_toml = _write_minimal_stage0_manifests(tmp_path)
    _, src_list = load_sources_lock(sources_lock)
    src_map = {s.id: s for s in src_list}
    _, _, steps = load_build_plan(plan_toml)
    gcc_step = next(s for s in steps if s.id == "gcc-pass1")

    fp1 = compute_step_fingerprint(
        gcc_step,
        src_map,
        "a" * 64,
        "b" * 64,
        {"target_triplet": "x86_64-furrbyte-linux-gnu"},
        {"binutils-pass1": "c" * 64},
    )
    fp_recipe_changed = compute_step_fingerprint(
        gcc_step,
        src_map,
        "d" * 64,
        "b" * 64,
        {"target_triplet": "x86_64-furrbyte-linux-gnu"},
        {"binutils-pass1": "c" * 64},
    )
    fp_dep_changed = compute_step_fingerprint(
        gcc_step,
        src_map,
        "a" * 64,
        "b" * 64,
        {"target_triplet": "x86_64-furrbyte-linux-gnu"},
        {"binutils-pass1": "e" * 64},
    )
    assert fp1 != fp_recipe_changed
    assert fp1 != fp_dep_changed


def test_sysroot_lock_blocks_concurrent_access(tmp_path: Path) -> None:
    lock_file = tmp_path / "manifests" / "m1.2" / ".sysroot.lock"
    with acquire_sysroot_lock(lock_file):
        with pytest.raises(SysrootLockError):
            with acquire_sysroot_lock(lock_file):
                pass


def _mock_lfs_layout_on_unprivileged_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    import platform
    from furrbyte_build import toolchain as tc_mod

    if platform.system() == "Windows":
        orig_layout = tc_mod.ensure_lfs_min_layout

        def _win_layout(lfs_root: Path) -> None:
            try:
                orig_layout(lfs_root)
            except OSError:
                for rel in ("etc", "var", "usr/bin", "usr/lib", "usr/sbin", "tools", "lib64"):
                    (lfs_root / rel).mkdir(parents=True, exist_ok=True)

        monkeypatch.setattr(tc_mod, "ensure_lfs_min_layout", _win_layout)


def test_single_step_rejects_missing_prerequisite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_lfs_layout_on_unprivileged_windows(monkeypatch)
    repo, sources_lock, plan_toml = _write_minimal_stage0_manifests(tmp_path)
    ws = tmp_path / "ws"
    report = build_toolchain(
        ws,
        sources_lock,
        plan_toml,
        repo / "keyrings",
        step_only="glibc-bootstrap",
        repo_root=repo,
        skip_prechecks=True,
    )
    assert report.passed is False
    assert any("prerequisite 'gcc-pass1'" in err for err in report.errors)


def test_build_toolchain_stops_on_failure_and_resumes_skipping_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_lfs_layout_on_unprivileged_windows(monkeypatch)
    repo, sources_lock, plan_toml = _write_minimal_stage0_manifests(tmp_path)
    ws = tmp_path / "ws"
    keyrings = repo / "keyrings"

    calls: list[tuple[str, str]] = []
    fail_configure_once = {"flag": True}

    def _create_sentinels(step_id: str) -> None:
        lfs = ws / "rootfs"
        if step_id == "binutils-pass1":
            for b in ("as", "ld"):
                p = lfs / "tools" / "bin" / f"x86_64-furrbyte-linux-gnu-{b}"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        elif step_id == "gcc-pass1":
            for b in ("gcc", "g++"):
                p = lfs / "tools" / "bin" / f"x86_64-furrbyte-linux-gnu-{b}"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        elif step_id == "linux-api-headers":
            for rel in ("usr/include/linux/version.h", "usr/include/asm/unistd.h"):
                p = lfs / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#define LINUX_VERSION_CODE 1\n", encoding="utf-8", newline="\n")
        elif step_id == "glibc-bootstrap":
            for rel in ("usr/lib/libc.so.6", "usr/lib/ld-linux-x86-64.so.2", "lib64/ld-linux-x86-64.so.2"):
                p = lfs / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("elf", encoding="utf-8", newline="\n")
        elif step_id == "libstdc++-pass1":
            for rel in (
                "usr/lib/libstdc++.so.6",
                "tools/x86_64-furrbyte-linux-gnu/include/c++/15.2.0/iostream",
            ):
                p = lfs / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("cpp", encoding="utf-8", newline="\n")

    class _Proc:
        def __init__(self, rc: int, out: str = "ok\n", err: str = "") -> None:
            self.returncode = rc
            self.stdout = out
            self.stderr = err

    def fake_run(cmd, env=None, capture_output=True, encoding="utf-8", errors="replace", check=False):
        recipe_name = Path(cmd[3]).name
        phase = cmd[4]
        step_id = recipe_name.split("-", 1)[1].removesuffix(".sh")
        calls.append((step_id, phase))
        if step_id == "gcc-pass1" and phase == "configure" and fail_configure_once["flag"]:
            step_bdir = Path(env["STEP_BUILD_DIR"])
            step_bdir.mkdir(parents=True, exist_ok=True)
            (step_bdir / "config.log").write_text("simulated configure error\n", encoding="utf-8")
            return _Proc(2, "", "configure failed")
        if phase == "install":
            _create_sentinels(step_id)
        return _Proc(0)

    # The stage runner is mocked and these fixtures contain no upstream tarballs.
    monkeypatch.setattr("furrbyte_build.toolchain.stage_verified_inputs", lambda *_: None)
    monkeypatch.setattr("furrbyte_build.toolchain.subprocess.run", fake_run)

    # First run: stops on gcc-pass1 configure failure, preserves config.log, does not build downstream.
    first = build_toolchain(ws, sources_lock, plan_toml, keyrings, repo_root=repo, skip_prechecks=True)
    assert first.passed is False
    assert [s.step_id for s in first.steps] == ["binutils-pass1", "gcc-pass1"]
    assert first.steps[0].status == "built"
    assert first.steps[1].status == "failed"
    assert (ws / "logs" / "m1.2" / "gcc-pass1" / "config.log").is_file()
    assert not any(sid == "linux-api-headers" for sid, _ in calls)

    # Second run: resumes by skipping binutils-pass1 and building remaining steps cleanly.
    calls.clear()
    fail_configure_once["flag"] = False
    second = build_toolchain(ws, sources_lock, plan_toml, keyrings, repo_root=repo, skip_prechecks=True)
    assert second.passed is True
    assert [s.status for s in second.steps] == ["skipped", "built", "built", "built", "built"]
    assert not any(sid == "binutils-pass1" for sid, _ in calls)

    # Changing upstream recipe invalidates downstream stamp on rerun.
    (repo / "bootstrap" / "recipes" / "m1.2" / "04-glibc-bootstrap.sh").write_text(
        "#!/usr/bin/env bash\n# modified\n", encoding="utf-8", newline="\n"
    )
    calls.clear()
    third = build_toolchain(ws, sources_lock, plan_toml, keyrings, repo_root=repo, skip_prechecks=True)
    assert third.passed is True
    assert [s.status for s in third.steps] == ["skipped", "skipped", "skipped", "built", "built"]

    # Manifest recorded all steps and key artifact digests.
    manifest = json.loads(Path(third.manifest_path).read_text(encoding="utf-8"))
    assert manifest["step_order"] == [
        "binutils-pass1",
        "gcc-pass1",
        "linux-api-headers",
        "glibc-bootstrap",
        "libstdc++-pass1",
    ]
    assert "usr/lib/libc.so.6" in manifest["artifact_sha256"]


def test_analyze_verbose_log_and_readelf_detect_isolation_and_contamination() -> None:
    ws = "/home/furbuild/furrbyte-workspace"
    lfs = f"{ws}/rootfs"
    tgt = "x86_64-furrbyte-linux-gnu"
    clean_cpp_log = f"""
#include <...> search starts here:
 {lfs}/tools/lib/gcc/{tgt}/15.2.0/../../../../{tgt}/include/c++/15.2.0
 {lfs}/tools/lib/gcc/{tgt}/15.2.0/../../../../{tgt}/include/c++/15.2.0/{tgt}
 {lfs}/tools/lib/gcc/{tgt}/15.2.0/include
 {lfs}/tools/lib/gcc/{tgt}/15.2.0/include-fixed
 {lfs}/usr/include
End of search list.
SEARCH_DIR("={lfs}/tools/{tgt}/lib64"); SEARCH_DIR("=/usr/local/lib64"); SEARCH_DIR("=/lib64"); SEARCH_DIR("=/usr/lib64"); SEARCH_DIR("=/usr/lib");
attempt to open {ws}/tmp/ccA6IjdQ.o succeeded
attempt to open {lfs}/lib/../lib/Scrt1.o succeeded
attempt to open {lfs}/lib/../lib/crti.o succeeded
attempt to open {lfs}/lib/../lib/libstdc++.so succeeded
attempt to open {lfs}/usr/lib/libc.so.6 succeeded
found ld-linux-x86-64.so.2 at {lfs}/usr/lib/ld-linux-x86-64.so.2
attempt to open {lfs}/lib/../lib/crtn.o succeeded
"""
    clean_res = analyze_verbose_compile_log(
        clean_cpp_log, lfs_root=lfs, target_triplet=tgt, is_cpp=True, tmpdir=f"{ws}/tmp"
    )
    assert clean_res["valid"] is True

    poisoned_log = clean_cpp_log.replace(f"{lfs}/usr/include", "/usr/include") + "\nattempt to open /lib/x86_64-linux-gnu/libc.so.6 succeeded\n"
    bad_res = analyze_verbose_compile_log(poisoned_log, lfs_root=lfs, target_triplet=tgt, is_cpp=True)
    assert bad_res["valid"] is False
    assert any("outside Furrbyte sysroot" in err for err in bad_res["errors"])
    assert any("/lib/x86_64-linux-gnu/libc.so.6" in err for err in bad_res["errors"])

    hdr = "  Class:                             ELF64\n  Machine:                           Advanced Micro Devices X86-64\n"
    interp_ok = f"      [Requesting program interpreter: {EXPECTED_INTERPRETER}]\n"
    dyn_ok = " 0x0000000000000001 (NEEDED)             Shared library: [libc.so.6]\n"
    assert analyze_readelf_output(hdr, interp_ok, dyn_ok, workspace_root="/home/furbuild/furrbyte-workspace")["valid"] is True

    interp_bad = "      [Requesting program interpreter: /home/furbuild/furrbyte-workspace/rootfs/lib64/ld-linux-x86-64.so.2]\n"
    dyn_bad = dyn_ok + " 0x000000000000001d (RUNPATH)            Library runpath: [/usr/lib/x86_64-linux-gnu]\n"
    bad_elf = analyze_readelf_output(hdr, interp_bad, dyn_bad, workspace_root="/home/furbuild/furrbyte-workspace")
    assert bad_elf["valid"] is False
    assert any("PT_INTERP" in e for e in bad_elf["errors"])
    assert any("RUNPATH" in e for e in bad_elf["errors"])

    loader_ok = f"\tlinux-vdso.so.1 (0x00007fff)\n\tlibc.so.6 => {lfs}/usr/lib/libc.so.6 (0x00007f00)\n"
    assert analyze_loader_list_output(loader_ok, lfs_root=lfs)["valid"] is True
    loader_bad = "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x00007f00)\n"
    assert analyze_loader_list_output(loader_bad, lfs_root=lfs)["valid"] is False

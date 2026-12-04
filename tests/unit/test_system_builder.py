"""Unit tests for furrbyte_build.system_builder (Stages 2/3/4, chroot safety, accounting, compat split)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from furrbyte_build.manifest import load_build_plan, load_sources_lock, validate_manifests
from furrbyte_build.system_builder import (
    DEFAULT_HARDENING_CFLAGS,
    DEFAULT_HARDENING_LDFLAGS,
    STAGE2_NAME,
    STAGE3_HARDENING_EXEMPT,
    STAGE3_NAME,
    STAGE4_NAME,
    STAGE_RECIPES,
    STAGE_STATE_SUBDIRS,
    _CHROOT_ENTER_SCRIPT,
    _step_sentinels,
    _validate_stage_source_completeness,
    build_chroot_command,
    diff_rootfs_snapshots,
    parse_chroot_probe_output,
    parse_native_compiler_output,
)
from furrbyte_build.toolchain import TARGET_TRIPLET, verify_toolchain

REAL_REPO = Path(__file__).resolve().parents[2]
REAL_SOURCES = REAL_REPO / "bootstrap" / "manifests" / "sources.lock"
REAL_PLAN = REAL_REPO / "build" / "manifests" / "m1-build-plan.toml"


def test_stage234_recipes_and_sentinels_cover_every_plan_step() -> None:
    report = validate_manifests(REAL_SOURCES, REAL_PLAN)
    assert report.valid
    _, _, steps = load_build_plan(REAL_PLAN)
    ws = Path("/tmp/demo-ws")

    for stage, recipes_map in STAGE_RECIPES.items():
        stage_steps = [s for s in steps if s.stage == stage]
        assert {s.id for s in stage_steps} == set(recipes_map.keys())
        sub = STAGE_STATE_SUBDIRS[stage]
        assert (REAL_REPO / "bootstrap" / "recipes" / sub / "_common.sh").is_file()
        for step in stage_steps:
            recipe_file = REAL_REPO / "bootstrap" / "recipes" / sub / recipes_map[step.id]
            assert recipe_file.is_file(), f"Missing recipe: {recipe_file}"
            sents = _step_sentinels(ws, stage, step.id)
            assert isinstance(sents, tuple) and len(sents) >= 1, f"Invalid sentinel(s) for {stage}:{step.id}: {sents!r}"


def test_stage_source_completeness_passes_on_real_recipes(tmp_path: Path) -> None:
    _, src_list = load_sources_lock(REAL_SOURCES)
    src_map = {s.id: s for s in src_list}
    _, _, all_steps = load_build_plan(REAL_PLAN)
    report = validate_manifests(REAL_SOURCES, REAL_PLAN)
    ws = tmp_path / "ws"
    (ws / "sources").mkdir(parents=True)
    for entry in src_list:
        (ws / "sources" / entry.filename).write_bytes(b"ok")

    for stage in (STAGE2_NAME, STAGE3_NAME, STAGE4_NAME):
        sub = STAGE_STATE_SUBDIRS[stage]
        stage_steps = {s.id: s for s in all_steps if s.stage == stage}
        stage_order = [sid for sid in report.build_order if sid in stage_steps]
        recipe_paths = {sid: REAL_REPO / "bootstrap" / "recipes" / sub / fname for sid, fname in STAGE_RECIPES[stage].items()}
        verified, errors = _validate_stage_source_completeness(ws, stage, stage_order, stage_steps, src_map, recipe_paths)
        assert errors == [], f"Source completeness failed for {stage}: {errors}"
        if stage in (STAGE2_NAME, STAGE3_NAME):
            assert len(verified) > 0


def test_build_chroot_command_enforces_rootless_mounts_and_clean_path(tmp_path: Path) -> None:
    cmd = build_chroot_command(
        tmp_path / "ws",
        tmp_path / "recipes",
        tmp_path / "build",
        "01-gettext-temp.sh",
        "build",
        16,
    )
    assert cmd[:7] == ["podman", "unshare", "unshare", "--mount", "--pid", "--net", "--fork"]
    assert "--net" in cmd[:8]
    assert "mode=0755 tmpfs \"$LFS/dev\"" in _CHROOT_ENTER_SCRIPT
    assert "mode=0755 tmpfs \"$LFS/run\"" in _CHROOT_ENTER_SCRIPT
    assert "mode=1777,nosuid,nodev tmpfs \"$LFS/dev/shm\"" in _CHROOT_ENTER_SCRIPT
    assert "remount,ro,bind \"$LFS/sources\"" in _CHROOT_ENTER_SCRIPT
    assert "PATH=/usr/bin:/usr/sbin" in _CHROOT_ENTER_SCRIPT
    assert "/recipes/01-gettext-temp.sh" in cmd

    hardened_cmd = build_chroot_command(
        tmp_path / "ws",
        tmp_path / "recipes",
        tmp_path / "build",
        "23-shadow.sh",
        "build",
        16,
        hardening=True,
    )
    assert DEFAULT_HARDENING_CFLAGS in hardened_cmd
    assert DEFAULT_HARDENING_LDFLAGS in hardened_cmd
    assert {"glibc", "gcc", "grub-efi"} <= STAGE3_HARDENING_EXEMPT


def test_diff_rootfs_snapshots_tracks_added_modified_and_removed() -> None:
    before = {
        "usr/bin/old": {"type": "file", "mode": "0o755", "uid": 0, "gid": 0, "size": 10, "target": None},
        "usr/bin/same": {"type": "file", "mode": "0o755", "uid": 0, "gid": 0, "size": 20, "target": None},
        "usr/bin/gone": {"type": "link", "mode": "0o777", "uid": 0, "gid": 0, "size": 4, "target": "same"},
    }
    after = {
        "usr/bin/old": {"type": "file", "mode": "0o755", "uid": 0, "gid": 0, "size": 15, "target": None},
        "usr/bin/same": {"type": "file", "mode": "0o755", "uid": 0, "gid": 0, "size": 20, "target": None},
        "usr/bin/new": {"type": "file", "mode": "0o644", "uid": 1000, "gid": 1000, "size": 5, "target": None},
    }
    diff = diff_rootfs_snapshots(before, after)
    assert diff["counts"] == {"added": 1, "modified": 1, "removed": 1}
    assert diff["added"][0]["path"] == "usr/bin/new"
    assert diff["modified"][0]["path"] == "usr/bin/old"
    assert diff["removed"] == ["usr/bin/gone"]


def test_parse_chroot_probe_output_valid_and_failure_modes() -> None:
    good = """UID=0
GID=0
PID=1
PATH=/usr/bin:/usr/sbin
LC_ALL=POSIX
---UID_MAP---
         0       1000          1
         1     100000      65536
---GID_MAP---
         0       1000          1
         1     100000      65536
---NSPID---
NSpid:\t1
---BOUNDARIES---
OK_ABSENT:/etc/debian_version
OK_ABSENT:/home/furbuild
OK_ABSENT:/mnt/c
OK_ABSENT:/usr/lib/x86_64-linux-gnu
SOURCES_RO=1
---VFS---
DEV_NULL=1
DEV_ZERO=1
URANDOM_BYTES=16
PTMX_TARGET=pts/ptmx
RW_/dev/shm=1
RW_/run=1
RW_/tmp=1
TMP_MODE=1777
PTY_OPEN_OK=/dev/pts/0
---TOOLS---
TOOL:bash=/usr/bin/bash
DSO:bash:libc.so.6 => /usr/lib/libc.so.6 (0x1234)
TOOL:gcc=/usr/bin/gcc
TOOL:g++=/usr/bin/g++
TOOL:as=/usr/bin/as
TOOL:ld=/usr/bin/ld
TOOL:readelf=/usr/bin/readelf
CHROOT_PROBE_DONE=1
"""
    res = parse_chroot_probe_output(good, host_uid=1000, host_mounts_after="tmpfs /run tmpfs rw 0 0\n", lfs_root="/ws/rootfs")
    assert res["valid"] is True

    bad_root = parse_chroot_probe_output(good, host_uid=0, host_mounts_after="", lfs_root="/ws/rootfs")
    assert bad_root["valid"] is False

    bad_leak = parse_chroot_probe_output(
        good.replace("OK_ABSENT:/etc/debian_version", "LEAK:/etc/debian_version")
        .replace("SOURCES_RO=1", "SOURCES_RO=0"),
        host_uid=1000,
        host_mounts_after="proc /ws/rootfs/proc proc rw 0 0\n",
        lfs_root="/ws/rootfs",
    )
    assert bad_leak["valid"] is False
    assert any("Host filesystem leaked" in e for e in bad_leak["errors"])
    assert any("read-only" in e for e in bad_leak["errors"])
    assert any("Mounts remained" in e for e in bad_leak["errors"])


def test_parse_native_compiler_output_valid_and_tools_leak_rejected() -> None:
    def make_case(name: str, out: str, lib_line: str = "/usr/lib/libc.so.6") -> str:
        return f"""===CASE:{name}===
COMPILE_RC=0
RUN_RC=0
STDOUT={out}
---DSOS---
\tlibc.so.6 => {lib_line} (0x1234)
---VLOG_START---
 /usr/libexec/gcc/x86_64-furrbyte-linux-gnu/15.2.0/cc1 -quiet foo.c
 /usr/bin/as -o /tmp/foo.o
 /usr/libexec/gcc/x86_64-furrbyte-linux-gnu/15.2.0/collect2 foo.o
#include <...> search starts here:
 /usr/lib/gcc/x86_64-furrbyte-linux-gnu/15.2.0/include
 /usr/include
End of search list.
attempt to open /usr/lib/Scrt1.o succeeded
attempt to open /usr/lib/crti.o succeeded
---VLOG_END---
"""

    good = (
        "PATH=/usr/bin:/usr/sbin\nTOOLS_EXISTS=0\n"
        "PROG:gcc=/usr/bin/gcc\nPROG:g++=/usr/bin/g++\nPROG:as=/usr/bin/as\nPROG:ld=/usr/bin/ld\n"
        + make_case("c", "furrbyte-native-c-ok")
        + make_case("cpp", "furrbyte-native-cpp-ok")
        + make_case("exceptions", "furrbyte-native-exc-ok")
        + make_case("pthread", "furrbyte-native-pthread-ok threads=4 sum=40000")
        + "NATIVE_COMPILER_PROBE_DONE=1\n"
    )
    ok = parse_native_compiler_output(good)
    assert ok["valid"] is True

    leaked = good.replace(" /usr/bin/as -o", " /tools/bin/as -o")
    bad = parse_native_compiler_output(leaked)
    assert bad["valid"] is False
    assert any("/tools" in e for e in bad["errors"])


def test_verify_toolchain_keeps_stage0_and_stage1_compat_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    lfs = ws / "rootfs"
    tools_bin = lfs / "tools" / "bin"
    tools_bin.mkdir(parents=True)
    for name in (
        f"{TARGET_TRIPLET}-gcc",
        f"{TARGET_TRIPLET}-g++",
        f"{TARGET_TRIPLET}-ar",
        f"{TARGET_TRIPLET}-as",
        f"{TARGET_TRIPLET}-ld",
        f"{TARGET_TRIPLET}-ranlib",
        f"{TARGET_TRIPLET}-readelf",
        f"{TARGET_TRIPLET}-strip",
    ):
        (tools_bin / name).write_text("tool", encoding="utf-8")
    (lfs / "usr" / "include" / "linux").mkdir(parents=True)
    (lfs / "usr" / "include" / "linux" / "version.h").write_text("#define LINUX_VERSION_CODE 397834\n", encoding="utf-8")
    (lfs / "usr" / "lib").mkdir(parents=True)
    (lfs / "usr" / "lib" / "libc.so.6").write_text("libc", encoding="utf-8")
    (lfs / "usr" / "lib" / "libstdc++.so.6").write_text("libstdc++", encoding="utf-8")
    (lfs / "usr" / "lib" / "libgcc_s.so.1").write_text("libgcc_s", encoding="utf-8")
    (lfs / "usr" / "lib" / "ld-linux-x86-64.so.2").write_text("ld", encoding="utf-8")
    (lfs / "lib64").mkdir(parents=True)
    (lfs / "lib64" / "ld-linux-x86-64.so.2").write_text("ld", encoding="utf-8")
    cxx_inc = lfs / "tools" / TARGET_TRIPLET / "include" / "c++" / "15.2.0"
    cxx_inc.mkdir(parents=True)
    (cxx_inc / "iostream").write_text("// iostream\n", encoding="utf-8")
    libgcc_inc = lfs / "tools" / "lib" / "gcc" / TARGET_TRIPLET / "15.2.0" / "include"
    libgcc_inc.mkdir(parents=True)
    (libgcc_inc / "limits.h").write_text("#include_next <limits.h>\n", encoding="utf-8")
    (ws / "manifests" / "m1.3").mkdir(parents=True)
    (ws / "manifests" / "m1.3" / "gcc-pass2.stamp.json").write_text(
        json.dumps({"status": "completed"}), encoding="utf-8"
    )

    recorded_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        recorded_cmds.append(list(cmd))
        if "-dumpmachine" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{TARGET_TRIPLET}\n", stderr="")
        if "-print-sysroot" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{lfs.resolve()}\n", stderr="")
        if "-print-prog-name=as" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{(lfs / 'tools' / TARGET_TRIPLET / 'bin' / 'as').resolve()}\n", stderr="")
        if "-print-prog-name=ld" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{(lfs / 'tools' / TARGET_TRIPLET / 'bin' / 'ld').resolve()}\n", stderr="")
        if "-print-libgcc-file-name" in cmd:
            return SimpleNamespace(returncode=0, stdout=str((libgcc_inc.parent / "libgcc.a").resolve()), stderr="")
        if "-o" in cmd:
            out = Path(cmd[cmd.index("-o") + 1])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("elf", encoding="utf-8")
            lfs_s = str(lfs.resolve())
            stderr = (
                "#include <...> search starts here:\n"
                f" {lfs_s}/tools/{TARGET_TRIPLET}/include/c++/15.2.0\n"
                f" {lfs_s}/tools/lib/gcc/{TARGET_TRIPLET}/15.2.0/include\n"
                f" {lfs_s}/usr/include\n"
                "End of search list.\n"
                f'SEARCH_DIR("={lfs_s}/usr/lib");\n'
                f"attempt to open {lfs_s}/usr/lib/Scrt1.o succeeded\n"
                f"attempt to open {lfs_s}/usr/lib/crti.o succeeded\n"
                f"attempt to open {lfs_s}/usr/lib/libstdc++.so succeeded\n"
                f"attempt to open {lfs_s}/usr/lib/libc.so.6 succeeded\n"
                f"found ld-linux-x86-64.so.2 at {lfs_s}/usr/lib/ld-linux-x86-64.so.2\n"
                f"attempt to open {lfs_s}/usr/lib/crtn.o succeeded\n"
            )
            return SimpleNamespace(returncode=0, stdout="", stderr=stderr)
        if "-h" in cmd:
            return SimpleNamespace(returncode=0, stdout="  Class: ELF64\n  Machine: Advanced Micro Devices X86-64\n", stderr="")
        if "-l" in cmd:
            return SimpleNamespace(returncode=0, stdout="      [Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]\n", stderr="")
        if "-d" in cmd:
            return SimpleNamespace(returncode=0, stdout=" 0x0000000000000001 (NEEDED) Shared library: [libc.so.6]\n", stderr="")
        if "--list" in cmd:
            lfs_s = str(lfs.resolve())
            return SimpleNamespace(returncode=0, stdout=f"\tlibc.so.6 => {lfs_s}/usr/lib/libc.so.6 (0x1234)\n", stderr="")
        if str(cmd[0]).endswith("ld-linux-x86-64.so.2"):
            return SimpleNamespace(returncode=0, stdout="furrbyte-c-ok mb=16 linux=0x6120a furrbyte-cpp-ok\n", stderr="")
        if cmd[0] == "ldd":
            return SimpleNamespace(returncode=0, stdout="libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    r_stage0 = verify_toolchain(ws)
    assert r_stage0.passed is True
    assert not any("-lgcc_s" in c for c in recorded_cmds)
    assert (ws / "artifacts" / "m1.2" / "verify-toolchain.json").is_file()
    assert not (ws / "artifacts" / "m1.3" / "verify-toolchain-stage1-compat.json").exists()

    recorded_cmds.clear()
    r_compat = verify_toolchain(ws, stage1_compat=True)
    assert r_compat.passed is True
    assert any("-lgcc_s" in c for c in recorded_cmds)
    assert any(c.id == "stage1-sysroot-compat-cpp-link" for c in r_compat.checks)
    assert (ws / "artifacts" / "m1.3" / "verify-toolchain-stage1-compat.json").is_file()

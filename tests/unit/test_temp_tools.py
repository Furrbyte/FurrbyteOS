"""Unit tests for furrbyte_build.temp_tools (M1.3 Stage 1 runner & verifier)."""

from __future__ import annotations

import json
import platform
from pathlib import Path

import pytest

from furrbyte_build.temp_tools import (
    M1_3_RECIPES,
    STAGE1_VERIFIED_ELFS,
    build_temp_tools,
    find_forbidden_artifacts,
)

REAL_REPO = Path(__file__).resolve().parents[2]
REAL_SOURCES = REAL_REPO / "bootstrap" / "manifests" / "sources.lock"
REAL_PLAN = REAL_REPO / "build" / "manifests" / "m1-build-plan.toml"
REAL_KEYRINGS = REAL_REPO / "bootstrap" / "manifests" / "keyrings"


def _seed_completed_stage0(ws: Path, libstdcxx_fp: str = "s0fp" + "0" * 60) -> None:
    lfs = ws / "rootfs"
    for rel in (
        "tools/bin/x86_64-furrbyte-linux-gnu-gcc",
        "tools/bin/x86_64-furrbyte-linux-gnu-ld",
        "usr/include/linux/version.h",
        "usr/lib/libc.so.6",
        "usr/lib/libstdc++.so.6",
    ):
        p = lfs / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("stage0", encoding="utf-8", newline="\n")

    stamp_path = ws / "manifests" / "m1.2" / "libstdc++-pass1.stamp.json"
    stamp_path.parent.mkdir(parents=True, exist_ok=True)
    stamp_path.write_text(
        json.dumps(
            {
                "step_id": "libstdc++-pass1",
                "status": "completed",
                "input_fingerprint": libstdcxx_fp,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _mock_lfs_layout_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from furrbyte_build import temp_tools as tt_mod

    if platform.system() == "Windows":
        def _win_layout(lfs_root: Path) -> None:
            for rel in ("etc", "var", "bin", "lib", "sbin", "usr/bin", "usr/lib", "usr/sbin", "tools", "lib64"):
                (lfs_root / rel).mkdir(parents=True, exist_ok=True)

        monkeypatch.setattr(tt_mod, "ensure_lfs_min_layout", _win_layout)


def test_stage1_recipes_all_exist_on_disk() -> None:
    recipes_dir = REAL_REPO / "bootstrap" / "recipes" / "m1.3"
    assert (recipes_dir / "_common.sh").is_file()
    assert len(M1_3_RECIPES) == 17
    for step_id, fname in M1_3_RECIPES.items():
        p = recipes_dir / fname
        assert p.is_file(), f"Missing recipe for {step_id}: {p}"


def test_build_temp_tools_fails_closed_without_stage0(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    report = build_temp_tools(
        ws,
        REAL_SOURCES,
        REAL_PLAN,
        REAL_KEYRINGS,
        repo_root=REAL_REPO,
        skip_prechecks=True,
    )
    assert report.passed is False
    assert any("libstdc++-pass1" in err for err in report.errors)


def test_build_temp_tools_failure_resume_invalidation_and_single_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_lfs_layout_on_windows(monkeypatch)
    ws = tmp_path / "ws"
    _seed_completed_stage0(ws)

    calls: list[tuple[str, str]] = []
    fail_xz_once = {"flag": True}

    def _create_stage1_sentinels(step_id: str) -> None:
        lfs = ws / "rootfs"
        mapping = {
            "m4-temp": ("usr/bin/m4",),
            "ncurses-temp": ("tools/bin/tic", "usr/lib/libncursesw.so.6", "usr/lib/libncurses.so", "usr/include/curses.h"),
            "bash-temp": ("usr/bin/bash", "bin/sh"),
            "coreutils-temp": ("usr/bin/ls", "usr/sbin/chroot", "usr/share/man/man8/chroot.8"),
            "diffutils-temp": ("usr/bin/diff",),
            "file-temp": ("usr/bin/file", "usr/lib/libmagic.so.1"),
            "findutils-temp": ("usr/bin/find",),
            "gawk-temp": ("usr/bin/gawk",),
            "grep-temp": ("usr/bin/grep",),
            "gzip-temp": ("usr/bin/gzip",),
            "make-temp": ("usr/bin/make",),
            "patch-temp": ("usr/bin/patch",),
            "sed-temp": ("usr/bin/sed",),
            "tar-temp": ("usr/bin/tar",),
            "xz-temp": ("usr/bin/xz", "usr/lib/liblzma.so.5"),
            "binutils-pass2": ("usr/bin/ld", "usr/bin/as"),
            "gcc-pass2": ("usr/bin/gcc", "usr/bin/g++", "usr/bin/cc", "usr/lib/libgcc_s.so.1", "usr/lib/libstdc++.so.6"),
        }
        for rel in mapping.get(step_id, ()):
            p = lfs / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("elf", encoding="utf-8", newline="\n")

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
        if step_id == "xz-temp" and phase == "configure" and fail_xz_once["flag"]:
            step_bdir = Path(env["STEP_BUILD_DIR"])
            step_bdir.mkdir(parents=True, exist_ok=True)
            (step_bdir / "config.log").write_text("simulated xz error\n", encoding="utf-8")
            return _Proc(2, "", "configure failed")
        if phase == "install":
            _create_stage1_sentinels(step_id)
        return _Proc(0)

    # The stage runner is mocked and these fixtures contain no upstream tarballs.
    monkeypatch.setattr("furrbyte_build.temp_tools.stage_verified_inputs", lambda *_: None)
    monkeypatch.setattr("furrbyte_build.temp_tools.subprocess.run", fake_run)

    # 1. Fails on xz-temp configure, stops before binutils-pass2 / gcc-pass2, preserves config.log
    r1 = build_temp_tools(ws, REAL_SOURCES, REAL_PLAN, REAL_KEYRINGS, jobs=12, repo_root=REAL_REPO, skip_prechecks=True)
    assert r1.passed is False
    assert r1.steps[-1].step_id == "xz-temp"
    assert r1.steps[-1].status == "failed"
    assert (ws / "logs" / "m1.3" / "xz-temp" / "config.log").is_file()
    assert not any(sid in ("binutils-pass2", "gcc-pass2") for sid, _ in calls)

    # 2. Resume skips completed 14 steps and finishes xz-temp + binutils-pass2 + gcc-pass2
    calls.clear()
    fail_xz_once["flag"] = False
    r2 = build_temp_tools(ws, REAL_SOURCES, REAL_PLAN, REAL_KEYRINGS, jobs=12, repo_root=REAL_REPO, skip_prechecks=True)
    assert r2.passed is True
    assert len(r2.steps) == 17
    assert [s.status for s in r2.steps[:14]] == ["skipped"] * 14
    assert [s.status for s in r2.steps[14:]] == ["built", "built", "built"]

    # 3. Single-step rerun on ncurses-temp invalidates downstream bash-temp!
    calls.clear()
    r3 = build_temp_tools(
        ws, REAL_SOURCES, REAL_PLAN, REAL_KEYRINGS, jobs=12, step_only="ncurses-temp", repo_root=REAL_REPO, skip_prechecks=True
    )
    assert r3.passed is True
    assert [s.step_id for s in r3.steps] == ["ncurses-temp"]
    assert not (ws / "manifests" / "m1.3" / "bash-temp.stamp.json").exists()

    # 4. Single-step rerun on bash-temp fails closed because ncurses-temp is valid, wait - bash depends on ncurses-temp which IS valid,
    #    whereas if ncurses-temp stamp is removed, bash-temp fails closed!
    (ws / "manifests" / "m1.3" / "ncurses-temp.stamp.json").unlink()
    r4 = build_temp_tools(
        ws, REAL_SOURCES, REAL_PLAN, REAL_KEYRINGS, jobs=12, step_only="bash-temp", repo_root=REAL_REPO, skip_prechecks=True
    )
    assert r4.passed is False
    assert any("prerequisite 'ncurses-temp'" in err for err in r4.errors)

    # 5. Stage 0 fingerprint drift invalidates Stage 1 stamps cleanly on next full run
    _seed_completed_stage0(ws, libstdcxx_fp="changed" + "1" * 57)
    calls.clear()
    r5 = build_temp_tools(ws, REAL_SOURCES, REAL_PLAN, REAL_KEYRINGS, jobs=12, repo_root=REAL_REPO, skip_prechecks=True)
    assert r5.passed is True
    assert all(s.status == "built" for s in r5.steps)


def test_find_forbidden_artifacts_helper(tmp_path: Path) -> None:
    lfs = tmp_path / "rootfs"
    (lfs / "usr" / "lib").mkdir(parents=True)
    assert find_forbidden_artifacts(lfs) == []
    (lfs / "usr" / "lib" / "libmagic.la").write_text("bad", encoding="utf-8")
    (lfs / "usr" / "lib" / "libbfd.a").write_text("bad", encoding="utf-8")
    assert find_forbidden_artifacts(lfs) == ["usr/lib/libmagic.la", "usr/lib/libbfd.a"]
    assert len(STAGE1_VERIFIED_ELFS) == 19

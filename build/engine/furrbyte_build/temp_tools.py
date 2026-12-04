"""M1.3 Stage 1 cross-temp-tools orchestration, stamp tracking, and verification."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import tempfile
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from furrbyte_build.manifest import load_build_plan, load_sources_lock, validate_manifests
from furrbyte_build.models import (
    BuildStep,
    CheckResult,
    CheckStatus,
    SourceEntry,
    StepBuildResult,
    StepPhaseResult,
    ToolchainBuildReport,
    ToolchainVerifyReport,
)
from furrbyte_build.toolchain import (
    GCC_VERSION,
    STEP_PHASES,
    SysrootLockError,
    TARGET_TRIPLET,
    _find_repo_root,
    _invalidate_downstream_stamps,
    _is_stamp_valid,
    _preserve_config_logs,
    _read_stamp,
    _sha256_file,
    acquire_sysroot_lock,
    analyze_loader_list_output,
    analyze_readelf_output,
    build_step_env,
    compute_step_fingerprint,
    ensure_lfs_min_layout,
)
from furrbyte_build.verify import stage_verified_inputs, verify_sources
from furrbyte_build.workspace import WORKSPACE_SUBDIRS, validate_workspace

M1_3_STAGE = "cross-temp-tools"
DEFAULT_TEMP_TOOLS_JOBS = 12

M1_3_RECIPES: dict[str, str] = {
    "m4-temp": "01-m4-temp.sh",
    "ncurses-temp": "02-ncurses-temp.sh",
    "bash-temp": "03-bash-temp.sh",
    "coreutils-temp": "04-coreutils-temp.sh",
    "diffutils-temp": "05-diffutils-temp.sh",
    "file-temp": "06-file-temp.sh",
    "findutils-temp": "07-findutils-temp.sh",
    "gawk-temp": "08-gawk-temp.sh",
    "grep-temp": "09-grep-temp.sh",
    "gzip-temp": "10-gzip-temp.sh",
    "make-temp": "11-make-temp.sh",
    "patch-temp": "12-patch-temp.sh",
    "sed-temp": "13-sed-temp.sh",
    "tar-temp": "14-tar-temp.sh",
    "xz-temp": "15-xz-temp.sh",
    "binutils-pass2": "16-binutils-pass2.sh",
    "gcc-pass2": "17-gcc-pass2.sh",
}

STAGE1_VERIFIED_ELFS: tuple[str, ...] = (
    "usr/bin/m4",
    "usr/bin/bash",
    "usr/bin/ls",
    "usr/sbin/chroot",
    "usr/bin/diff",
    "usr/bin/file",
    "usr/bin/find",
    "usr/bin/gawk",
    "usr/bin/grep",
    "usr/bin/gzip",
    "usr/bin/make",
    "usr/bin/patch",
    "usr/bin/sed",
    "usr/bin/tar",
    "usr/bin/xz",
    "usr/bin/ld",
    "usr/bin/as",
    "usr/bin/gcc",
    "usr/bin/g++",
)

STAGE1_RUNTIME_PROBES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("usr/bin/bash", ("--version",)),
    ("usr/bin/ls", ("--version",)),
    ("usr/bin/gawk", ("--version",)),
    ("usr/bin/make", ("--version",)),
    ("usr/bin/tar", ("--version",)),
    ("usr/bin/xz", ("--version",)),
    ("usr/bin/file", ("--version",)),
    ("usr/bin/ld", ("--version",)),
    ("usr/bin/gcc", ("-v",)),
    ("usr/bin/g++", ("--version",)),
)

FORBIDDEN_LIBTOOL_ARCHIVES: tuple[str, ...] = (
    "usr/lib/libmagic.la",
    "usr/lib/liblzma.la",
    "usr/lib/libbfd.a",
    "usr/lib/libbfd.la",
    "usr/lib/libctf.a",
    "usr/lib/libctf.la",
    "usr/lib/libctf-nobfd.a",
    "usr/lib/libctf-nobfd.la",
    "usr/lib/libopcodes.a",
    "usr/lib/libopcodes.la",
    "usr/lib/libsframe.a",
    "usr/lib/libsframe.la",
    "usr/lib/libstdc++.la",
    "usr/lib/libstdc++exp.la",
    "usr/lib/libstdc++fs.la",
    "usr/lib/libsupc++.la",
)


def _step_sentinels(lfs_root: Path, step_id: str) -> tuple[Path, ...]:
    """Return expected target artifacts confirming a cached Stage 1 step."""
    mapping: dict[str, tuple[Path, ...]] = {
        "m4-temp": (lfs_root / "usr" / "bin" / "m4",),
        "ncurses-temp": (
            lfs_root / "tools" / "bin" / "tic",
            lfs_root / "usr" / "lib" / "libncursesw.so.6",
            lfs_root / "usr" / "lib" / "libncurses.so",
            lfs_root / "usr" / "include" / "curses.h",
        ),
        "bash-temp": (lfs_root / "usr" / "bin" / "bash", lfs_root / "bin" / "sh"),
        "coreutils-temp": (
            lfs_root / "usr" / "bin" / "ls",
            lfs_root / "usr" / "sbin" / "chroot",
            lfs_root / "usr" / "share" / "man" / "man8" / "chroot.8",
        ),
        "diffutils-temp": (lfs_root / "usr" / "bin" / "diff",),
        "file-temp": (lfs_root / "usr" / "bin" / "file", lfs_root / "usr" / "lib" / "libmagic.so.1"),
        "findutils-temp": (lfs_root / "usr" / "bin" / "find",),
        "gawk-temp": (lfs_root / "usr" / "bin" / "gawk",),
        "grep-temp": (lfs_root / "usr" / "bin" / "grep",),
        "gzip-temp": (lfs_root / "usr" / "bin" / "gzip",),
        "make-temp": (lfs_root / "usr" / "bin" / "make",),
        "patch-temp": (lfs_root / "usr" / "bin" / "patch",),
        "sed-temp": (lfs_root / "usr" / "bin" / "sed",),
        "tar-temp": (lfs_root / "usr" / "bin" / "tar",),
        "xz-temp": (lfs_root / "usr" / "bin" / "xz", lfs_root / "usr" / "lib" / "liblzma.so.5"),
        "binutils-pass2": (lfs_root / "usr" / "bin" / "ld", lfs_root / "usr" / "bin" / "as"),
        "gcc-pass2": (
            lfs_root / "usr" / "bin" / "gcc",
            lfs_root / "usr" / "bin" / "g++",
            lfs_root / "usr" / "bin" / "cc",
            lfs_root / "usr" / "lib" / "libgcc_s.so.1",
            lfs_root / "usr" / "lib" / "libstdc++.so.6",
        ),
    }
    return mapping.get(step_id, ())


def _verify_stage0_prerequisite(ws: Path, lfs_root: Path) -> tuple[str | None, list[str]]:
    """Verify completed Stage 0 (M1.2) prerequisite and return `libstdc++-pass1` fingerprint."""
    errors: list[str] = []
    m12_stamp = _read_stamp(ws / "manifests" / "m1.2" / "libstdc++-pass1.stamp.json")
    if not m12_stamp or m12_stamp.get("status") != "completed":
        errors.append(
            "Stage 0 prerequisite 'libstdc++-pass1' is missing or incomplete. Run build-toolchain (M1.2) first."
        )
        return None, errors

    required_stage0 = (
        lfs_root / "tools" / "bin" / f"{TARGET_TRIPLET}-gcc",
        lfs_root / "tools" / "bin" / f"{TARGET_TRIPLET}-ld",
        lfs_root / "usr" / "include" / "linux" / "version.h",
        lfs_root / "usr" / "lib" / "libc.so.6",
        lfs_root / "usr" / "lib" / "libstdc++.so.6",
    )
    missing = [str(p) for p in required_stage0 if not (p.exists() or p.is_symlink())]
    if missing:
        errors.append(f"Stage 0 files missing from {lfs_root}: {', '.join(missing)}")
        return None, errors

    return str(m12_stamp.get("input_fingerprint", "")), []


def _collect_m13_artifact_hashes(lfs_root: Path) -> dict[str, str]:
    """Compute SHA-256 digests of built Stage 1 target ELFs and shared libraries."""
    candidates = [
        *(lfs_root / rel for rel in STAGE1_VERIFIED_ELFS),
        lfs_root / "tools" / "bin" / "tic",
        lfs_root / "usr" / "lib" / "libncursesw.so.6",
        lfs_root / "usr" / "lib" / "libmagic.so.1",
        lfs_root / "usr" / "lib" / "liblzma.so.5",
        lfs_root / "usr" / "lib" / "libgcc_s.so.1",
        lfs_root / "usr" / "lib" / "libstdc++.so.6",
    ]
    hashes: dict[str, str] = {}
    for path in candidates:
        resolved = path.resolve() if path.is_symlink() else path
        if resolved.is_file():
            rel = str(path.relative_to(lfs_root)).replace("\\", "/")
            hashes[rel] = _sha256_file(resolved)
    return hashes


def _write_m13_manifest(
    ws: Path,
    state_dir: Path,
    lfs_root: Path,
    build_order: list[str],
    jobs: int,
    stage0_fingerprint: str,
    step_results: dict[str, StepBuildResult],
) -> Path:
    """Persist consolidated `m1.3-temp-tools-manifest.json` and `artifact-sha256sums.txt`."""
    steps_payload: dict[str, Any] = {}
    for sid in build_order:
        stamp = _read_stamp(state_dir / f"{sid}.stamp.json")
        if stamp:
            steps_payload[sid] = stamp
        elif sid in step_results:
            steps_payload[sid] = step_results[sid].to_dict()
        else:
            steps_payload[sid] = {"step_id": sid, "status": "not-built"}

    artifact_hashes = _collect_m13_artifact_hashes(lfs_root)
    sums_dir = ws / "artifacts" / "m1.3"
    sums_dir.mkdir(parents=True, exist_ok=True)
    sums_path = sums_dir / "artifact-sha256sums.txt"
    sums_lines = [f"{digest}  rootfs/{rel}" for rel, digest in sorted(artifact_hashes.items())]
    sums_path.write_text("\n".join(sums_lines) + ("\n" if sums_lines else ""), encoding="utf-8", newline="\n")

    manifest_path = state_dir / "m1.3-temp-tools-manifest.json"
    manifest_payload = {
        "schema_version": 1,
        "milestone": "M1.3",
        "stage": M1_3_STAGE,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": {
            "os": platform.system(),
            "arch": platform.machine(),
            "kernel": platform.release(),
        },
        "target_triplet": TARGET_TRIPLET,
        "workspace": str(ws),
        "lfs_root": str(lfs_root),
        "tools_root": str(lfs_root / "tools"),
        "stage0_libstdcxx_fingerprint": stage0_fingerprint,
        "build_params": {
            "jobs": jobs,
            "lfs_methodology": "LFS 13.0-systemd Chapter 6",
        },
        "step_order": build_order,
        "steps": steps_payload,
        "artifact_sha256": artifact_hashes,
        "artifact_sha256sums_file": str(sums_path),
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest_path


def _stage1_context(
    sources_path: Path,
    plan_path: Path,
    repo_root: Path,
) -> tuple[dict[str, SourceEntry], dict[str, BuildStep], list[str], dict[str, Path]]:
    """Load Stage 1 steps, sources, deterministic order, and recipe paths."""
    _, src_list = load_sources_lock(sources_path)
    src_map = {s.id: s for s in src_list}
    _, _, all_steps = load_build_plan(plan_path)
    man_report = validate_manifests(sources_path, plan_path)

    stage_steps = {st.id: st for st in all_steps if st.stage == M1_3_STAGE}
    stage_order = [sid for sid in man_report.build_order if sid in stage_steps]
    recipes_dir = repo_root / "bootstrap" / "recipes" / "m1.3"
    recipe_paths = {sid: recipes_dir / fname for sid, fname in M1_3_RECIPES.items()}
    return src_map, stage_steps, stage_order, recipe_paths


def build_temp_tools(
    workspace: Path,
    sources_path: Path,
    plan_path: Path,
    keyring_dir: Path,
    *,
    jobs: int = DEFAULT_TEMP_TOOLS_JOBS,
    step_only: str | None = None,
    force: bool = False,
    keep_build_dir: bool = False,
    repo_root: Path | None = None,
    skip_prechecks: bool = False,
) -> ToolchainBuildReport:
    """Execute Stage 1 M1.3 temporary tools build (all 17 steps or a single verified step)."""
    effective_repo = (repo_root or _find_repo_root()).resolve()
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    state_dir = ws / "manifests" / "m1.3"
    logs_root = ws / "logs" / "m1.3"
    manifest_path = state_dir / "m1.3-temp-tools-manifest.json"
    errors: list[str] = []
    results: list[StepBuildResult] = []
    results_by_id: dict[str, StepBuildResult] = {}

    if jobs < 1:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Invalid --jobs value {jobs}: must be >= 1."],
        )

    ws_check = validate_workspace(ws, effective_repo)
    if not ws_check.valid:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=ws_check.errors,
        )

    man_report = validate_manifests(sources_path, plan_path)
    if not man_report.valid or man_report.pending_pin_sources > 0:
        errs = list(man_report.errors)
        if man_report.pending_pin_sources > 0:
            errs.append(f"Found {man_report.pending_pin_sources} pending-pin sources; all sources must be pinned.")
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=errs,
        )

    src_map, stage_steps, stage_order, recipe_paths = _stage1_context(sources_path, plan_path, effective_repo)
    if step_only and step_only not in stage_steps:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Unknown M1.3 step '{step_only}'. Valid steps: {', '.join(stage_order)}"],
        )

    common_m12 = effective_repo / "bootstrap" / "recipes" / "m1.2" / "_common.sh"
    common_m13 = effective_repo / "bootstrap" / "recipes" / "m1.3" / "_common.sh"
    for helper_path in (common_m12, common_m13):
        if not helper_path.is_file():
            return ToolchainBuildReport(
                passed=False,
                stage=M1_3_STAGE,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=[f"Missing shared recipe helper: {helper_path}"],
            )
    for sid in stage_order:
        rpath = recipe_paths.get(sid)
        if not rpath or not rpath.is_file():
            return ToolchainBuildReport(
                passed=False,
                stage=M1_3_STAGE,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=[f"Missing recipe script for step '{sid}': {rpath}"],
            )

    stage0_fp, stage0_errs = _verify_stage0_prerequisite(ws, lfs_root)
    if stage0_errs or stage0_fp is None:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=stage0_errs,
        )

    if not skip_prechecks:
        ver_report = verify_sources(
            sources_path,
            ws / "sources",
            verify_signatures=True,
            keyring_dir=keyring_dir,
        )
        if not ver_report.passed:
            failed_msgs = [
                f"{item.id} ({item.filename}): {item.reason}"
                for item in ver_report.results
                if item.status == CheckStatus.FAIL
            ]
            return ToolchainBuildReport(
                passed=False,
                stage=M1_3_STAGE,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=["Pre-build M1.3 source verification failed:", *ver_report.manifest_errors, *failed_msgs],
            )

    for subdir in WORKSPACE_SUBDIRS:
        (ws / subdir).mkdir(parents=True, exist_ok=True)
    ensure_lfs_min_layout(lfs_root)
    state_dir.mkdir(parents=True, exist_ok=True)
    logs_root.mkdir(parents=True, exist_ok=True)

    common_sha = hashlib.sha256((common_m12.read_bytes() + b"\n" + common_m13.read_bytes())).hexdigest()
    env_params = {
        "target_triplet": TARGET_TRIPLET,
        "lfs_root": str(lfs_root),
        "tools_root": str(tools_root),
        "gcc_version": GCC_VERSION,
        "methodology": "LFS-13.0-systemd-Ch6",
        "stage0_libstdcxx_fingerprint": stage0_fp,
    }

    try:
        lock_ctx = acquire_sysroot_lock(ws / "manifests" / ".sysroot.lock")
    except Exception as exc:  # pragma: no cover
        return ToolchainBuildReport(
            passed=False,
            stage=M1_3_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[str(exc)],
        )

    try:
        with lock_ctx, tempfile.TemporaryDirectory(prefix="verified-", dir=ws / "tmp") as inputs_dir:
            fingerprints: dict[str, str] = {"libstdc++-pass1": stage0_fp}
            recipe_hashes: dict[str, str] = {}
            for sid in stage_order:
                step = stage_steps[sid]
                rsha = _sha256_file(recipe_paths[sid])
                recipe_hashes[sid] = rsha
                dep_fps = {dep: fingerprints[dep] for dep in step.depends_on}
                fingerprints[sid] = compute_step_fingerprint(step, src_map, rsha, common_sha, env_params, dep_fps)

            if step_only:
                for dep in stage_steps[step_only].depends_on:
                    if dep == "libstdc++-pass1":
                        continue
                    dep_stamp = _read_stamp(state_dir / f"{dep}.stamp.json")
                    if not _is_stamp_valid(dep_stamp, fingerprints[dep], _step_sentinels(lfs_root, dep)):
                        errors.append(
                            f"Cannot run step '{step_only}' alone: prerequisite '{dep}' is missing, "
                            "incomplete, or stale. Run full build-temp-tools first."
                        )
                if errors:
                    return ToolchainBuildReport(
                        passed=False,
                        stage=M1_3_STAGE,
                        workspace=str(ws),
                        lfs_root=str(lfs_root),
                        tools_root=str(tools_root),
                        target_triplet=TARGET_TRIPLET,
                        jobs=jobs,
                        manifest_path=str(manifest_path),
                        errors=errors,
                    )
                target_steps = [step_only]
            else:
                target_steps = list(stage_order)

            for sid in target_steps:
                step = stage_steps[sid]
                fp = fingerprints[sid]
                rpath = recipe_paths[sid]
                rsha = recipe_hashes[sid]
                stamp_path = state_dir / f"{sid}.stamp.json"
                sentinels = _step_sentinels(lfs_root, sid)
                src_meta = {
                    src_id: {
                        "version": src_map[src_id].version,
                        "filename": src_map[src_id].filename,
                        "sha256": src_map[src_id].sha256,
                    }
                    for src_id in step.sources
                }

                should_skip = (
                    (not force) and (step_only is None) and _is_stamp_valid(_read_stamp(stamp_path), fp, sentinels)
                )
                if should_skip:
                    res = StepBuildResult(
                        step_id=sid,
                        status="skipped",
                        input_fingerprint=fp,
                        recipe_path=str(rpath),
                        recipe_sha256=rsha,
                        sources=src_meta,
                        message="Up-to-date stamp and installed sentinels verified",
                    )
                    results.append(res)
                    results_by_id[sid] = res
                    continue

                _invalidate_downstream_stamps(state_dir, sid, stage_steps)
                step_build_dir = ws / "build" / "m1.3" / sid
                step_log_dir = logs_root / sid
                step_log_dir.mkdir(parents=True, exist_ok=True)
                stage_verified_inputs(ws / "sources", Path(inputs_dir), (src_map[k] for k in step.sources))
                clean_env = build_step_env(ws, step_build_dir=step_build_dir, jobs=jobs)
                clean_env["SOURCES_DIR"] = inputs_dir

                phases_done: list[StepPhaseResult] = []
                step_failed_msg = ""
                for phase in STEP_PHASES:
                    phase_log = step_log_dir / f"{phase}.log"
                    started = time.monotonic()
                    try:
                        proc = subprocess.run(
                            ["bash", "--noprofile", "--norc", str(rpath), phase],
                            env=clean_env,
                            capture_output=True,
                            encoding="utf-8",
                            errors="replace",
                            check=False,
                        )
                        rc = proc.returncode
                        combined = proc.stdout + (f"\n--- STDERR ---\n{proc.stderr}" if proc.stderr else "")
                    except OSError as exc:
                        rc = 127
                        combined = f"Failed launching bash recipe: {exc}\n"

                    elapsed = round(time.monotonic() - started, 3)
                    phase_log.write_text(combined, encoding="utf-8", newline="\n")
                    p_status = CheckStatus.PASS if rc == 0 else CheckStatus.FAIL
                    phases_done.append(
                        StepPhaseResult(
                            phase=phase,
                            status=p_status,
                            returncode=rc,
                            duration_seconds=elapsed,
                            log_path=str(phase_log),
                        )
                    )
                    if rc != 0:
                        step_failed_msg = f"Phase '{phase}' failed with exit code {rc} (see {phase_log})"
                        _preserve_config_logs(step_build_dir, step_log_dir)
                        break

                if step_failed_msg:
                    failed_payload = {
                        "step_id": sid,
                        "status": "failed",
                        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
                        "input_fingerprint": fp,
                        "recipe_path": str(rpath),
                        "recipe_sha256": rsha,
                        "jobs": jobs,
                        "sources": src_meta,
                        "phases": [p.to_dict() for p in phases_done],
                        "error": step_failed_msg,
                        "build_dir": str(step_build_dir),
                    }
                    stamp_path.write_text(json.dumps(failed_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
                    res = StepBuildResult(
                        step_id=sid,
                        status="failed",
                        input_fingerprint=fp,
                        recipe_path=str(rpath),
                        recipe_sha256=rsha,
                        sources=src_meta,
                        phases=phases_done,
                        message=step_failed_msg,
                        build_dir=str(step_build_dir),
                    )
                    results.append(res)
                    results_by_id[sid] = res
                    errors.append(f"{sid}: {step_failed_msg}")
                    break

                if not keep_build_dir and step_build_dir.exists():
                    shutil.rmtree(step_build_dir, ignore_errors=True)

                stamp_payload = {
                    "step_id": sid,
                    "status": "completed",
                    "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                    "input_fingerprint": fp,
                    "recipe_path": str(rpath),
                    "recipe_sha256": rsha,
                    "jobs": jobs,
                    "sources": src_meta,
                    "phases": [p.to_dict() for p in phases_done],
                }
                stamp_path.write_text(json.dumps(stamp_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
                res = StepBuildResult(
                    step_id=sid,
                    status="built",
                    input_fingerprint=fp,
                    recipe_path=str(rpath),
                    recipe_sha256=rsha,
                    sources=src_meta,
                    phases=phases_done,
                    message="Built, installed, and post-checked cleanly",
                )
                results.append(res)
                results_by_id[sid] = res

            manifest_path = _write_m13_manifest(
                ws, state_dir, lfs_root, stage_order, jobs, stage0_fp, results_by_id
            )
    except SysrootLockError as exc:
        errors.append(str(exc))

    return ToolchainBuildReport(
        passed=len(errors) == 0 and all(r.status in ("built", "skipped") for r in results),
        stage=M1_3_STAGE,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(tools_root),
        target_triplet=TARGET_TRIPLET,
        jobs=jobs,
        manifest_path=str(manifest_path),
        steps=results,
        errors=errors,
    )


def find_forbidden_artifacts(lfs_root: Path, forbidden_relpaths: tuple[str, ...] = FORBIDDEN_LIBTOOL_ARCHIVES) -> list[str]:
    """Return relative paths of any forbidden `.la`/`.a` files still present in `lfs_root`."""
    return [rel for rel in forbidden_relpaths if (lfs_root / rel).exists()]


def verify_temp_tools(workspace: Path) -> ToolchainVerifyReport:
    """Verify Stage 1 binaries, symlinks, absence of `.la`/`.a`, ELF isolation, and target-loader execution."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    readelf_bin = tools_root / "bin" / f"{TARGET_TRIPLET}-readelf"
    target_ld = lfs_root / "usr" / "lib" / "ld-linux-x86-64.so.2"
    artifacts_dir = ws / "artifacts" / "m1.3"
    logs_dir = ws / "logs" / "m1.3"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "verify-temp-tools.log"

    checks: list[CheckResult] = []
    artifacts_meta: dict[str, Any] = {}
    clean_env = build_step_env(ws, step_build_dir=ws / "tmp")

    # 1. Symlinks, headers, libraries, and forbidden .la/.a cleanup
    required_paths = [
        lfs_root / "tools" / "bin" / "tic",
        lfs_root / "usr" / "lib" / "libncursesw.so.6",
        lfs_root / "usr" / "include" / "curses.h",
        lfs_root / "usr" / "sbin" / "chroot",
        lfs_root / "usr" / "share" / "man" / "man8" / "chroot.8",
        lfs_root / "usr" / "lib" / "libmagic.so.1",
        lfs_root / "usr" / "lib" / "liblzma.so.5",
        lfs_root / "usr" / "lib" / "libgcc_s.so.1",
        lfs_root / "usr" / "lib" / "libstdc++.so.6",
        *(lfs_root / rel for rel in STAGE1_VERIFIED_ELFS),
    ]
    missing_files = [str(p) for p in required_paths if not p.exists()]
    curses_h = lfs_root / "usr" / "include" / "curses.h"
    curses_ok = curses_h.is_file() and bool(
        re.search(r"^#if 1$", curses_h.read_text(encoding="utf-8", errors="replace"), re.M)
    )
    symlinks_ok = (
        (lfs_root / "bin" / "sh").is_symlink()
        and os.readlink(lfs_root / "bin" / "sh") == "bash"
        and (lfs_root / "usr" / "lib" / "libncurses.so").is_symlink()
        and os.readlink(lfs_root / "usr" / "lib" / "libncurses.so") == "libncursesw.so"
        and (lfs_root / "usr" / "bin" / "cc").is_symlink()
        and os.readlink(lfs_root / "usr" / "bin" / "cc") == "gcc"
    )
    if missing_files or not curses_ok or not symlinks_ok:
        checks.append(
            CheckResult(
                "stage1-layout",
                CheckStatus.FAIL,
                f"Stage 1 layout incomplete: missing={missing_files}, curses_if1={curses_ok}, symlinks={symlinks_ok}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "stage1-layout",
                CheckStatus.PASS,
                f"All {len(STAGE1_VERIFIED_ELFS)} ELFs, host tic, chroot.8, libs, curses.h (#if 1), and symlinks verified",
            )
        )

    forbidden = find_forbidden_artifacts(lfs_root)
    if forbidden:
        checks.append(
            CheckResult(
                "forbidden-la-static",
                CheckStatus.FAIL,
                f"Forbidden .la/.a archives still present: {', '.join(forbidden)}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "forbidden-la-static",
                CheckStatus.PASS,
                f"All {len(FORBIDDEN_LIBTOOL_ARCHIVES)} forbidden .la/.a archives absent",
            )
        )

    # 2. ELF metadata & target-loader `--list` verification for all 19 Stage 1 binaries
    elf_failures: list[str] = []
    loader_list_failures: list[str] = []
    lib_dir = str(lfs_root / "usr" / "lib")

    for rel in STAGE1_VERIFIED_ELFS:
        bin_path = lfs_root / rel
        if not bin_path.is_file():
            elf_failures.append(f"{rel}: missing")
            continue
        if readelf_bin.is_file():
            hdr_out = subprocess.run(
                [str(readelf_bin), "-h", str(bin_path)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            int_out = subprocess.run(
                [str(readelf_bin), "-l", str(bin_path)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            dyn_out = subprocess.run(
                [str(readelf_bin), "-d", str(bin_path)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            res = analyze_readelf_output(hdr_out, int_out, dyn_out, workspace_root=str(ws))
            if not res["valid"]:
                elf_failures.append(f"{rel}: {'; '.join(res['errors'])}")

        if target_ld.is_file():
            list_proc = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, "--list", str(bin_path)],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            list_res = analyze_loader_list_output(list_proc.stdout, lfs_root=str(lfs_root))
            if list_proc.returncode != 0 or not list_res["valid"]:
                loader_list_failures.append(f"{rel}: {'; '.join(list_res['errors']) or f'rc={list_proc.returncode}'}")
            else:
                artifacts_meta[rel] = {"sha256": _sha256_file(bin_path), "dsos": list_res["resolved"]}

    if not readelf_bin.is_file() or elf_failures:
        checks.append(
            CheckResult(
                "elf-metadata-all",
                CheckStatus.FAIL,
                f"readelf checks failed: {elf_failures or ['missing cross readelf']}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "elf-metadata-all",
                CheckStatus.PASS,
                f"All {len(STAGE1_VERIFIED_ELFS)} binaries are ELF64 x86-64 with PT_INTERP=/lib64/ld-linux-x86-64.so.2 and zero host RPATH",
            )
        )

    if not target_ld.is_file() or loader_list_failures:
        checks.append(
            CheckResult(
                "target-loader-dso-list-all",
                CheckStatus.FAIL,
                f"Target loader DSO resolution failed: {loader_list_failures or ['missing target ld-linux']}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "target-loader-dso-list-all",
                CheckStatus.PASS,
                f"All {len(STAGE1_VERIFIED_ELFS)} binaries resolve 100% DSOs exclusively inside {lib_dir}",
            )
        )

    # 3. Execute representative Stage 1 binaries via target loader + verify gcc-pass2 POSIX threads
    for rel, args in STAGE1_RUNTIME_PROBES:
        bin_path = lfs_root / rel
        chk_id = f"runtime-{Path(rel).name}"
        if not bin_path.is_file() or not target_ld.is_file():
            checks.append(CheckResult(chk_id, CheckStatus.FAIL, f"Missing binary or loader for {rel}"))
            continue
        exec_proc = subprocess.run(
            [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, str(bin_path), *args],
            env={"LC_ALL": "POSIX"},
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        combined = (exec_proc.stdout + "\n" + exec_proc.stderr).strip()
        first_line = combined.splitlines()[0] if combined else ""
        if exec_proc.returncode != 0:
            checks.append(CheckResult(chk_id, CheckStatus.FAIL, f"{rel} {' '.join(args)} exited {exec_proc.returncode}"))
            continue
        if rel == "usr/bin/gcc" and "Thread model: posix" not in combined:
            checks.append(CheckResult(chk_id, CheckStatus.FAIL, f"gcc-pass2 missing 'Thread model: posix': {combined}"))
            continue
        extra = " (Thread model: posix)" if rel == "usr/bin/gcc" else ""
        checks.append(CheckResult(chk_id, CheckStatus.PASS, f"{rel}: {first_line}{extra}"))

    summary = {status.value: 0 for status in CheckStatus}
    for chk in checks:
        summary[chk.status.value] += 1
    passed = summary[CheckStatus.FAIL.value] == 0

    report = ToolchainVerifyReport(
        passed=passed,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(tools_root),
        target_triplet=TARGET_TRIPLET,
        checks=checks,
        summary=summary,
        artifacts=artifacts_meta,
        log_path=str(log_path),
    )

    log_lines = [
        f"Furrbyte M1.3 Temp-Tools Verification Report ({datetime.now(timezone.utc).isoformat()})",
        f"Status: {'PASS' if passed else 'FAIL'}",
        f"Workspace: {ws}",
        f"LFS Sysroot: {lfs_root}",
        "",
        "Checks:",
        *[f"  [{c.status.value:4s}] {c.id}: {c.summary}" for c in checks],
        "",
        f"Summary: {summary}",
    ]
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8", newline="\n")
    (artifacts_dir / "verify-temp-tools.json").write_text(
        json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report

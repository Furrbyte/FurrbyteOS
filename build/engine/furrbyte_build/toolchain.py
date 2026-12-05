"""M1.2 cross-toolchain orchestration, stamp tracking, and ELF verification."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import posixpath
import re
import shutil
import tempfile
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows lacks fcntl
    fcntl = None  # type: ignore[assignment]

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
from furrbyte_build.verify import stage_verified_inputs, verify_sources
from furrbyte_build.workspace import WORKSPACE_SUBDIRS, validate_workspace

M1_2_STAGE = "bootstrap-toolchain"
TARGET_TRIPLET = "x86_64-furrbyte-linux-gnu"
GCC_VERSION = "15.2.0"
DEFAULT_JOBS = 6
EXPECTED_INTERPRETER = "/lib64/ld-linux-x86-64.so.2"
STEP_PHASES: tuple[str, ...] = ("extract", "configure", "build", "install", "post")

M1_2_RECIPES: dict[str, str] = {
    "binutils-pass1": "01-binutils-pass1.sh",
    "gcc-pass1": "02-gcc-pass1.sh",
    "linux-api-headers": "03-linux-api-headers.sh",
    "glibc-bootstrap": "04-glibc-bootstrap.sh",
    "libstdc++-pass1": "05-libstdc++-pass1.sh",
}

EXPECTED_TOOLCHAIN_BINARIES: tuple[str, ...] = (
    f"{TARGET_TRIPLET}-gcc",
    f"{TARGET_TRIPLET}-g++",
    f"{TARGET_TRIPLET}-as",
    f"{TARGET_TRIPLET}-ld",
    f"{TARGET_TRIPLET}-ar",
    f"{TARGET_TRIPLET}-ranlib",
    f"{TARGET_TRIPLET}-readelf",
    f"{TARGET_TRIPLET}-strip",
)

_DUMMY_C_SOURCE = r"""#include <limits.h>
#include <linux/version.h>
#include <stdio.h>

int main(void) {
    printf("furrbyte-c-ok mb=%d linux=0x%x\n", MB_LEN_MAX, LINUX_VERSION_CODE);
    return 0;
}
"""

_DUMMY_CPP_SOURCE = r"""#include <iostream>
#include <string>
#include <vector>

int main() {
    std::vector<std::string> items{"furrbyte", "cpp", "ok"};
    std::cout << items[0] << "-" << items[1] << "-" << items[2] << "\n";
    return 0;
}
"""


class SysrootLockError(RuntimeError):
    """Raised when another process concurrently holds the workspace sysroot lock."""


def _sha256_file(path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of `path`."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _find_repo_root(start: Path | None = None) -> Path:
    """Locate repository root relative to package module."""
    here = (start or Path(__file__)).resolve()
    for candidate in [here, *here.parents]:
        if (candidate / ".git").exists() or (candidate / "pyproject.toml").is_file():
            return candidate
    return Path.cwd().resolve()


@contextmanager
def acquire_sysroot_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive non-blocking lock guarding concurrent sysroot mutations."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is not None:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise SysrootLockError(
                    f"Sysroot lock '{lock_path}' is already held by another build or verify process."
                ) from exc
            os.ftruncate(fd, 0)
            os.write(fd, f"pid={os.getpid()} utc={datetime.now(timezone.utc).isoformat()}\n".encode("utf-8"))
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        return

    # Exclusive lockfile fallback on platforms without fcntl (e.g., Windows unit tests).
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
    except FileExistsError as exc:
        raise SysrootLockError(
            f"Sysroot lock '{lock_path}' is already held by another build or verify process."
        ) from exc
    try:
        os.write(fd, f"pid={os.getpid()} utc={datetime.now(timezone.utc).isoformat()}\n".encode("utf-8"))
        os.close(fd)
        yield
    finally:
        try:
            lock_path.unlink()
        except OSError:
            pass


def ensure_lfs_min_layout(lfs_root: Path) -> None:
    """Create minimal LFS 13.0 Chapter 4.2 directory layout inside `lfs_root`."""
    for rel in ("etc", "var", "usr/bin", "usr/lib", "usr/sbin", "tools"):
        (lfs_root / rel).mkdir(parents=True, exist_ok=True)

    for link_name in ("bin", "lib", "sbin"):
        link_path = lfs_root / link_name
        expected_target = f"usr/{link_name}"
        if link_path.is_symlink():
            if os.readlink(link_path) != expected_target:
                raise RuntimeError(
                    f"Sysroot symlink '{link_path}' points to {os.readlink(link_path)!r}, expected {expected_target!r}."
                )
        elif link_path.exists():
            raise RuntimeError(f"Sysroot path '{link_path}' must be a symlink to '{expected_target}', not a directory.")
        else:
            link_path.symlink_to(expected_target)

    (lfs_root / "lib64").mkdir(parents=True, exist_ok=True)


def build_step_env(
    workspace: Path,
    step_build_dir: Path | None = None,
    jobs: int = DEFAULT_JOBS,
) -> dict[str, str]:
    """Build a strictly sanitized `env -i` environment dictionary for M1.2 execution."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    env = {
        "HOME": str(ws / "tmp"),
        "TMPDIR": str(ws / "tmp"),
        "TERM": "xterm-256color",
        "PS1": r"\u:\w\$ ",
        "LC_ALL": "POSIX",
        "LFS": str(lfs_root),
        "LFS_TGT": TARGET_TRIPLET,
        "FURRBYTE_TGT": TARGET_TRIPLET,
        "FURRBYTE_WORKSPACE": str(ws),
        "FURRBYTE_SYSROOT": str(lfs_root),
        "FURRBYTE_TOOLS": str(tools_root),
        "FURRBYTE_STAGING": str(ws / "staging"),
        "FURRBYTE_CACHE": str(ws / "cache"),
        "CONFIG_SITE": str(lfs_root / "usr" / "share" / "config.site"),
        "SOURCES_DIR": str(ws / "sources"),
        "STEP_BUILD_DIR": str(step_build_dir.resolve() if step_build_dir else ws / "build" / "m1.2"),
        "JOBS": str(jobs),
        "MAKEFLAGS": f"-j{jobs}",
        "PATH": f"{tools_root / 'bin'}:/usr/bin:/bin",
    }
    return env


def compute_step_fingerprint(
    step: BuildStep,
    source_entries: dict[str, SourceEntry],
    recipe_sha256: str,
    common_recipe_sha256: str,
    env_params: dict[str, str],
    dep_fingerprints: dict[str, str],
) -> str:
    """Compute a deterministic input hash covering sources, recipes, params, and deps."""
    payload = {
        "step_id": step.id,
        "stage": step.stage,
        "recipe_sha256": recipe_sha256,
        "common_recipe_sha256": common_recipe_sha256,
        "sources": {
            sid: {
                "version": source_entries[sid].version,
                "filename": source_entries[sid].filename,
                "sha256": source_entries[sid].sha256,
            }
            for sid in sorted(step.sources)
        },
        "env_params": {k: env_params[k] for k in sorted(env_params)},
        "depends_on": {dep: dep_fingerprints.get(dep, "") for dep in sorted(step.depends_on)},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _step_sentinels(lfs_root: Path, step_id: str) -> tuple[Path, ...]:
    """Return required installed sentinel outputs used to confirm a cached step stamp."""
    tools_bin = lfs_root / "tools" / "bin"
    mapping: dict[str, tuple[Path, ...]] = {
        "binutils-pass1": (tools_bin / f"{TARGET_TRIPLET}-as", tools_bin / f"{TARGET_TRIPLET}-ld"),
        "gcc-pass1": (tools_bin / f"{TARGET_TRIPLET}-gcc", tools_bin / f"{TARGET_TRIPLET}-g++"),
        "linux-api-headers": (
            lfs_root / "usr" / "include" / "linux" / "version.h",
            lfs_root / "usr" / "include" / "asm" / "unistd.h",
        ),
        "glibc-bootstrap": (
            lfs_root / "usr" / "lib" / "libc.so.6",
            lfs_root / "usr" / "lib" / "ld-linux-x86-64.so.2",
            lfs_root / "lib64" / "ld-linux-x86-64.so.2",
        ),
        "libstdc++-pass1": (
            lfs_root / "usr" / "lib" / "libstdc++.so.6",
            lfs_root / "tools" / TARGET_TRIPLET / "include" / "c++" / GCC_VERSION / "iostream",
        ),
    }
    return mapping.get(step_id, ())


def _read_stamp(stamp_path: Path) -> dict[str, Any] | None:
    """Load step stamp JSON if present and valid JSON."""
    if not stamp_path.is_file():
        return None
    try:
        data = json.loads(stamp_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _is_stamp_valid(
    stamp: dict[str, Any] | None,
    expected_fingerprint: str,
    sentinels: tuple[Path, ...],
) -> bool:
    """Verify stamp represents a completed run with matching inputs and present outputs."""
    if not stamp:
        return False
    if stamp.get("status") != "completed":
        return False
    if stamp.get("input_fingerprint") != expected_fingerprint:
        return False
    return all(path.exists() or path.is_symlink() for path in sentinels)


def _invalidate_downstream_stamps(
    state_dir: Path,
    changed_step_id: str,
    stage_steps: dict[str, BuildStep],
) -> None:
    """Remove cached stamps for all steps downstream of `changed_step_id`."""
    dependents: dict[str, list[str]] = {sid: [] for sid in stage_steps}
    for sid, st in stage_steps.items():
        for dep in st.depends_on:
            if dep in dependents:
                dependents[dep].append(sid)

    queue = list(dependents.get(changed_step_id, []))
    visited: set[str] = set()
    while queue:
        cur = queue.pop(0)
        if cur in visited:
            continue
        visited.add(cur)
        stamp_file = state_dir / f"{cur}.stamp.json"
        if stamp_file.exists():
            stamp_file.unlink()
        queue.extend(dependents.get(cur, []))


def _preserve_config_logs(step_build_dir: Path, step_log_dir: Path) -> None:
    """Copy any `config.log` diagnostics from failed build trees into `step_log_dir`."""
    if not step_build_dir.is_dir():
        return
    step_log_dir.mkdir(parents=True, exist_ok=True)
    for idx, cfg_log in enumerate(sorted(step_build_dir.rglob("config.log")), start=1):
        suffix = f".{idx}" if idx > 1 else ""
        dest = step_log_dir / f"config.log{suffix}"
        try:
            shutil.copy2(cfg_log, dest)
        except OSError:
            pass


def _collect_key_artifact_hashes(lfs_root: Path) -> dict[str, str]:
    """Compute SHA-256 digests of key built cross-toolchain binaries and target libraries."""
    candidates = [
        *(lfs_root / "tools" / "bin" / name for name in EXPECTED_TOOLCHAIN_BINARIES),
        lfs_root / "usr" / "include" / "linux" / "version.h",
        lfs_root / "usr" / "lib" / "libc.so.6",
        lfs_root / "usr" / "lib" / "ld-linux-x86-64.so.2",
        lfs_root / "usr" / "lib" / "Scrt1.o",
        lfs_root / "usr" / "lib" / "crti.o",
        lfs_root / "usr" / "lib" / "crtn.o",
        lfs_root / "usr" / "lib" / "libstdc++.so.6",
        lfs_root / "tools" / TARGET_TRIPLET / "include" / "c++" / GCC_VERSION / "iostream",
    ]
    hashes: dict[str, str] = {}
    for path in candidates:
        resolved = path.resolve() if path.is_symlink() else path
        if resolved.is_file():
            rel = str(path.relative_to(lfs_root)).replace("\\", "/")
            hashes[rel] = _sha256_file(resolved)
    return hashes


def _write_m12_manifest(
    ws: Path,
    state_dir: Path,
    lfs_root: Path,
    stage_steps: dict[str, BuildStep],
    build_order: list[str],
    jobs: int,
    step_results: dict[str, StepBuildResult],
) -> Path:
    """Persist consolidated `m1.2-toolchain-manifest.json` and `artifact-sha256sums.txt`."""
    steps_payload: dict[str, Any] = {}
    for sid in build_order:
        stamp = _read_stamp(state_dir / f"{sid}.stamp.json")
        if stamp:
            steps_payload[sid] = stamp
        elif sid in step_results:
            steps_payload[sid] = step_results[sid].to_dict()
        else:
            steps_payload[sid] = {"step_id": sid, "status": "not-built"}

    artifact_hashes = _collect_key_artifact_hashes(lfs_root)
    sums_dir = ws / "artifacts" / "m1.2"
    sums_dir.mkdir(parents=True, exist_ok=True)
    sums_path = sums_dir / "artifact-sha256sums.txt"
    sums_lines = [f"{digest}  rootfs/{rel}" for rel, digest in sorted(artifact_hashes.items())]
    sums_path.write_text("\n".join(sums_lines) + ("\n" if sums_lines else ""), encoding="utf-8", newline="\n")

    manifest_path = state_dir / "m1.2-toolchain-manifest.json"
    manifest_payload = {
        "schema_version": 1,
        "milestone": "M1.2",
        "stage": M1_2_STAGE,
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
        "build_params": {
            "jobs": jobs,
            "lfs_methodology": "LFS 13.0-systemd Chapter 4.2 & Chapter 5",
        },
        "step_order": build_order,
        "steps": steps_payload,
        "artifact_sha256": artifact_hashes,
        "artifact_sha256sums_file": str(sums_path),
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest_path


def _stage0_context(
    sources_path: Path,
    plan_path: Path,
    repo_root: Path,
) -> tuple[dict[str, SourceEntry], dict[str, BuildStep], list[str], dict[str, Path]]:
    """Load Stage 0 steps, sources, topological order, and recipe paths."""
    _, src_list = load_sources_lock(sources_path)
    src_map = {s.id: s for s in src_list}
    _, _, all_steps = load_build_plan(plan_path)
    man_report = validate_manifests(sources_path, plan_path)

    stage_steps = {st.id: st for st in all_steps if st.stage == M1_2_STAGE}
    stage_order = [sid for sid in man_report.build_order if sid in stage_steps]
    recipes_dir = repo_root / "bootstrap" / "recipes" / "m1.2"
    recipe_paths = {sid: recipes_dir / fname for sid, fname in M1_2_RECIPES.items()}
    return src_map, stage_steps, stage_order, recipe_paths


def build_toolchain(
    workspace: Path,
    sources_path: Path,
    plan_path: Path,
    keyring_dir: Path,
    *,
    jobs: int = DEFAULT_JOBS,
    step_only: str | None = None,
    force: bool = False,
    keep_build_dir: bool = False,
    repo_root: Path | None = None,
    skip_prechecks: bool = False,
) -> ToolchainBuildReport:
    """Execute Stage 0 M1.2 cross-toolchain build (all steps or a single verified step)."""
    effective_repo = (repo_root or _find_repo_root()).resolve()
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    state_dir = ws / "manifests" / "m1.2"
    logs_root = ws / "logs" / "m1.2"
    manifest_path = state_dir / "m1.2-toolchain-manifest.json"
    errors: list[str] = []
    results: list[StepBuildResult] = []
    results_by_id: dict[str, StepBuildResult] = {}

    if jobs < 1:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_2_STAGE,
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
            stage=M1_2_STAGE,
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
            stage=M1_2_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=errs,
        )

    src_map, stage_steps, stage_order, recipe_paths = _stage0_context(sources_path, plan_path, effective_repo)
    if step_only and step_only not in stage_steps:
        return ToolchainBuildReport(
            passed=False,
            stage=M1_2_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Unknown M1.2 step '{step_only}'. Valid steps: {', '.join(stage_order)}"],
        )

    common_recipe = effective_repo / "bootstrap" / "recipes" / "m1.2" / "_common.sh"
    if not common_recipe.is_file():
        return ToolchainBuildReport(
            passed=False,
            stage=M1_2_STAGE,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Missing shared recipe helper: {common_recipe}"],
        )
    for sid in stage_order:
        rpath = recipe_paths.get(sid)
        if not rpath or not rpath.is_file():
            return ToolchainBuildReport(
                passed=False,
                stage=M1_2_STAGE,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=[f"Missing recipe script for step '{sid}': {rpath}"],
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
                stage=M1_2_STAGE,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=["Pre-build M1.2 source verification failed:", *ver_report.manifest_errors, *failed_msgs],
            )

    for subdir in WORKSPACE_SUBDIRS:
        (ws / subdir).mkdir(parents=True, exist_ok=True)
    ensure_lfs_min_layout(lfs_root)
    state_dir.mkdir(parents=True, exist_ok=True)
    logs_root.mkdir(parents=True, exist_ok=True)

    common_sha = _sha256_file(common_recipe)
    env_params = {
        "target_triplet": TARGET_TRIPLET,
        "lfs_root": str(lfs_root),
        "tools_root": str(tools_root),
        "gcc_version": GCC_VERSION,
        "methodology": "LFS-13.0-systemd",
    }

    try:
        lock_ctx = acquire_sysroot_lock(ws / "manifests" / ".sysroot.lock")
    except Exception as exc:  # pragma: no cover
        return ToolchainBuildReport(
            passed=False,
            stage=M1_2_STAGE,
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
            fingerprints: dict[str, str] = {}
            recipe_hashes: dict[str, str] = {}
            for sid in stage_order:
                step = stage_steps[sid]
                rsha = _sha256_file(recipe_paths[sid])
                recipe_hashes[sid] = rsha
                dep_fps = {dep: fingerprints[dep] for dep in step.depends_on}
                fingerprints[sid] = compute_step_fingerprint(step, src_map, rsha, common_sha, env_params, dep_fps)

            if step_only:
                for dep in stage_steps[step_only].depends_on:
                    dep_stamp = _read_stamp(state_dir / f"{dep}.stamp.json")
                    if not _is_stamp_valid(dep_stamp, fingerprints[dep], _step_sentinels(lfs_root, dep)):
                        errors.append(
                            f"Cannot run step '{step_only}' alone: prerequisite '{dep}' is missing, "
                            "incomplete, or stale. Run full build-toolchain first."
                        )
                if errors:
                    return ToolchainBuildReport(
                        passed=False,
                        stage=M1_2_STAGE,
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

                should_skip = (not force) and (step_only is None) and _is_stamp_valid(_read_stamp(stamp_path), fp, sentinels)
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

                # Invalidate downstream stamps before mutating sysroot/tools for this step.
                _invalidate_downstream_stamps(state_dir, sid, stage_steps)
                step_build_dir = ws / "build" / "m1.2" / sid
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

            manifest_path = _write_m12_manifest(ws, state_dir, lfs_root, stage_steps, stage_order, jobs, results_by_id)
    except SysrootLockError as exc:
        errors.append(str(exc))

    return ToolchainBuildReport(
        passed=len(errors) == 0 and all(r.status in ("built", "skipped") for r in results),
        stage=M1_2_STAGE,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(tools_root),
        target_triplet=TARGET_TRIPLET,
        jobs=jobs,
        manifest_path=str(manifest_path),
        steps=results,
        errors=errors,
    )


def analyze_verbose_compile_log(
    log_text: str,
    *,
    lfs_root: str,
    target_triplet: str,
    is_cpp: bool = False,
    tmpdir: str | None = None,
) -> dict[str, Any]:
    """Inspect `-v -Wl,--verbose` output for sysroot isolation and host leakage."""
    norm_lfs = posixpath.normpath(lfs_root)
    lfs_prefix = norm_lfs.rstrip("/") + "/"
    norm_tmp_prefix = (posixpath.normpath(tmpdir).rstrip("/") + "/") if tmpdir else None

    lines = log_text.splitlines()
    include_dirs: list[str] = []
    in_includes = False
    for line in lines:
        stripped = line.strip()
        if stripped == "#include <...> search starts here:":
            in_includes = True
            continue
        if in_includes:
            if stripped == "End of search list.":
                in_includes = False
                continue
            if stripped:
                include_dirs.append(posixpath.normpath(stripped))

    search_dirs: list[str] = []
    for match in re.finditer(r'SEARCH_DIR\("([^"]+)"\)', log_text):
        search_dirs.append(match.group(1))

    opened_raw = re.findall(r"attempt to open (.+?) succeeded", log_text)
    opened_paths = [posixpath.normpath(p) for p in opened_raw]
    found_ld_match = re.search(r"found (ld-linux-x86-64\.so\.2) at (.+)", log_text)
    found_ld_path = posixpath.normpath(found_ld_match.group(2).strip()) if found_ld_match else ""

    errors: list[str] = []
    if not include_dirs:
        errors.append("No `#include <...>` search directory list found in compiler verbose output.")
    for inc in include_dirs:
        if not inc.startswith(lfs_prefix):
            errors.append(f"Header search path outside Furrbyte sysroot: {inc}")

    expected_sys_inc = f"{lfs_prefix}usr/include"
    if expected_sys_inc not in include_dirs:
        errors.append(f"Expected sysroot C headers missing from include search list: {expected_sys_inc}")

    if is_cpp:
        expected_cpp_inc = f"{lfs_prefix}tools/{target_triplet}/include/c++/{GCC_VERSION}"
        if expected_cpp_inc not in include_dirs:
            errors.append(f"Expected target C++ header dir missing: {expected_cpp_inc}")

    if not search_dirs:
        errors.append("No linker SEARCH_DIR entries found.")
    for sdir in search_dirs:
        if not sdir.startswith("="):
            errors.append(f"Non-sysroot linker SEARCH_DIR entry: {sdir}")
        if "x86_64-linux-gnu" in sdir:
            errors.append(f"Host Debian multiarch path leaked into linker SEARCH_DIR: {sdir}")

    if not opened_paths:
        errors.append("Linker verbose log did not record any `attempt to open ... succeeded` files.")
    sysroot_opened: list[str] = []
    for opened in opened_paths:
        if (
            norm_tmp_prefix
            and opened.startswith(norm_tmp_prefix)
            and Path(opened).name.startswith("cc")
            and opened.endswith(".o")
        ):
            # Temporary object assembled from the test source itself inside workspace/tmp.
            continue
        if not opened.startswith(lfs_prefix):
            errors.append(f"Host file opened during target link: {opened}")
        else:
            sysroot_opened.append(opened)

    has_crt_start = any(p.endswith("/Scrt1.o") or p.endswith("/crt1.o") for p in sysroot_opened)
    has_crti = any(p.endswith("/crti.o") for p in sysroot_opened)
    has_crtn = any(p.endswith("/crtn.o") for p in sysroot_opened)
    has_libc = any(p.endswith("/libc.so.6") for p in sysroot_opened)
    if not (has_crt_start and has_crti and has_crtn):
        errors.append("Missing required Furrbyte sysroot CRT objects (crt1/Scrt1.o, crti.o, crtn.o).")
    if not has_libc:
        errors.append("Target libc.so.6 was not opened from Furrbyte sysroot.")
    if is_cpp and not any(
        p.endswith("/libstdc++.so") or p.endswith("/libstdc++.so.6") for p in sysroot_opened
    ):
        errors.append("Target libstdc++.so(.6) was not opened from Furrbyte sysroot.")

    if not found_ld_path or not found_ld_path.startswith(lfs_prefix):
        errors.append(f"Target dynamic linker not resolved inside sysroot (found: {found_ld_path!r}).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "include_dirs": include_dirs,
        "search_dirs": search_dirs,
        "opened_paths": sysroot_opened,
        "found_ld_path": found_ld_path,
    }


def analyze_readelf_output(
    header_text: str,
    interp_text: str,
    dynamic_text: str,
    *,
    workspace_root: str,
    allowed_rpaths: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Inspect `readelf -h/-l/-d` outputs for target ELF architecture, PT_INTERP, and RPATH."""
    errors: list[str] = []
    if "ELF64" not in header_text:
        errors.append("Target binary is not ELF64.")
    if "Advanced Micro Devices X86-64" not in header_text:
        errors.append("Target binary Machine is not x86-64.")

    interp_match = re.search(r"\[Requesting program interpreter:\s*([^\]]+)\]", interp_text)
    interpreter = interp_match.group(1).strip() if interp_match else ""
    if interpreter != EXPECTED_INTERPRETER:
        errors.append(f"PT_INTERP is {interpreter!r}, expected {EXPECTED_INTERPRETER!r}.")
    if workspace_root and workspace_root in interpreter:
        errors.append(f"PT_INTERP contains host workspace path: {interpreter!r}.")

    rpath_entries = re.findall(r"\((?:RPATH|RUNPATH)\)\s+Library runpath:\s+\[([^\]]+)\]", dynamic_text)
    rpath_entries.extend(re.findall(r"\((?:RPATH|RUNPATH)\)\s+Library rpath:\s+\[([^\]]+)\]", dynamic_text))
    for rp in rpath_entries:
        if rp in allowed_rpaths:
            continue
        if workspace_root in rp or "/mnt/" in rp or "x86_64-linux-gnu" in rp or rp.startswith("/usr"):
            errors.append(f"Unsafe RPATH/RUNPATH embedded in target ELF: {rp!r}")

    needed = re.findall(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]", dynamic_text)
    if "libc.so.6" not in needed:
        errors.append("Target ELF is missing DT_NEEDED libc.so.6.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "interpreter": interpreter,
        "rpath_entries": rpath_entries,
        "needed": needed,
    }


def analyze_loader_list_output(list_output: str, *, lfs_root: str, staging_lib: str | None = None) -> dict[str, Any]:
    """Verify target DSO resolution against the sysroot and optional package library directory."""
    lfs_prefix = lfs_root.rstrip("/") + "/"
    prefixes = (lfs_prefix, staging_lib.rstrip("/") + "/") if staging_lib else (lfs_prefix,)
    resolved: list[str] = []
    errors: list[str] = []
    for raw_line in list_output.splitlines():
        line = raw_line.strip()
        if not line or "linux-vdso.so" in line:
            continue
        if "not found" in line:
            errors.append(f"Target loader failed to locate shared library: {line}")
            continue
        if "=>" in line:
            rhs = line.split("=>", 1)[1].strip()
            path_part = rhs.split("(", 1)[0].strip()
            if path_part:
                resolved.append(path_part)
                if not path_part.startswith(prefixes):
                    errors.append(f"Target loader resolved DSO outside Furrbyte sysroot: {line}")

    if not any(p.startswith(lfs_prefix) and p.endswith("/libc.so.6") for p in resolved):
        errors.append("Target loader --list did not resolve Furrbyte libc.so.6.")
    return {"valid": len(errors) == 0, "errors": errors, "resolved": resolved}


def verify_toolchain(workspace: Path, *, stage1_compat: bool = False) -> ToolchainVerifyReport:
    """Verify M1.2 cross-toolchain (`stage1_compat=False`) or explicit Stage 1 sysroot `-lgcc_s` compat."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    tools_bin = tools_root / "bin"
    if stage1_compat:
        artifacts_dir = ws / "artifacts" / "m1.3"
        logs_dir = ws / "logs" / "m1.3"
        log_path = logs_dir / "verify-toolchain-stage1-compat.log"
        json_report_path = artifacts_dir / "verify-toolchain-stage1-compat.json"
        prefix_file = "dummy-stage1-compat"
    else:
        artifacts_dir = ws / "artifacts" / "m1.2"
        logs_dir = ws / "logs" / "m1.2"
        log_path = logs_dir / "verify-toolchain.log"
        json_report_path = artifacts_dir / "verify-toolchain.json"
        prefix_file = "dummy"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    checks: list[CheckResult] = []
    artifacts_meta: dict[str, Any] = {}
    host_tool_deps: list[str] = []
    clean_env = build_step_env(ws, step_build_dir=ws / "tmp")

    # 1. Binary presence & identity
    missing_bins = [name for name in EXPECTED_TOOLCHAIN_BINARIES if not (tools_bin / name).is_file()]
    if missing_bins:
        checks.append(
            CheckResult(
                "toolchain-binaries",
                CheckStatus.FAIL,
                f"Missing cross-toolchain binaries in {tools_bin}: {', '.join(missing_bins)}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "toolchain-binaries",
                CheckStatus.PASS,
                f"All {len(EXPECTED_TOOLCHAIN_BINARIES)} cross-tools present in {tools_bin}",
            )
        )

    gcc_bin = tools_bin / f"{TARGET_TRIPLET}-gcc"
    gxx_bin = tools_bin / f"{TARGET_TRIPLET}-g++"
    readelf_bin = tools_bin / f"{TARGET_TRIPLET}-readelf"
    target_ld = lfs_root / "usr" / "lib" / "ld-linux-x86-64.so.2"

    if gcc_bin.is_file():
        dumpmachine = subprocess.run(
            [str(gcc_bin), "-dumpmachine"], env=clean_env, capture_output=True, text=True, check=False
        ).stdout.strip()
        if dumpmachine == TARGET_TRIPLET:
            checks.append(CheckResult("gcc-dumpmachine", CheckStatus.PASS, f"gcc -dumpmachine == {dumpmachine}"))
        else:
            checks.append(
                CheckResult(
                    "gcc-dumpmachine",
                    CheckStatus.FAIL,
                    f"gcc -dumpmachine returned {dumpmachine!r}, expected {TARGET_TRIPLET!r}",
                )
            )

        sysroot_out = subprocess.run(
            [str(gcc_bin), "-print-sysroot"], env=clean_env, capture_output=True, text=True, check=False
        ).stdout.strip()
        if Path(sysroot_out).resolve() == lfs_root:
            checks.append(CheckResult("gcc-sysroot", CheckStatus.PASS, f"gcc -print-sysroot == {sysroot_out}"))
        else:
            checks.append(
                CheckResult(
                    "gcc-sysroot",
                    CheckStatus.FAIL,
                    f"gcc -print-sysroot is {sysroot_out!r}, expected {str(lfs_root)!r}",
                )
            )

        prog_as = subprocess.run(
            [str(gcc_bin), "-print-prog-name=as"], env=clean_env, capture_output=True, text=True, check=False
        ).stdout.strip()
        prog_ld = subprocess.run(
            [str(gcc_bin), "-print-prog-name=ld"], env=clean_env, capture_output=True, text=True, check=False
        ).stdout.strip()
        if str(tools_root) in prog_as and str(tools_root) in prog_ld:
            checks.append(
                CheckResult(
                    "gcc-prog-as-ld",
                    CheckStatus.PASS,
                    f"as={prog_as}, ld={prog_ld}",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "gcc-prog-as-ld",
                    CheckStatus.FAIL,
                    f"Cross-assembler/linker not isolated in {tools_root}: as={prog_as!r}, ld={prog_ld!r}",
                )
            )

        libgcc_out = subprocess.run(
            [str(gcc_bin), "-print-libgcc-file-name"], env=clean_env, capture_output=True, text=True, check=False
        ).stdout.strip()
        limits_h = Path(libgcc_out).parent / "include" / "limits.h"
        if limits_h.is_file() and "include_next <limits.h>" in limits_h.read_text(encoding="utf-8", errors="replace"):
            checks.append(CheckResult("gcc-limits-header", CheckStatus.PASS, f"Full limits.h verified at {limits_h}"))
        else:
            checks.append(CheckResult("gcc-limits-header", CheckStatus.FAIL, f"Full limits.h missing at {limits_h}"))

        # Informational separation: host Debian dynamic deps of the cross-compiler host binary itself.
        ldd_host = subprocess.run(["ldd", str(gcc_bin)], capture_output=True, text=True, check=False)
        if ldd_host.returncode == 0:
            host_tool_deps = [line.strip() for line in ldd_host.stdout.splitlines() if line.strip()]
            checks.append(
                CheckResult(
                    "host-compiler-runtime-info",
                    CheckStatus.PASS,
                    f"Host cross-compiler '{gcc_bin.name}' dynamically links {len(host_tool_deps)} host runtime entries",
                    {"ldd": host_tool_deps},
                )
            )

    # 2. Required sysroot files & absence of .la files
    sysroot_req = (
        lfs_root / "usr" / "include" / "linux" / "version.h",
        lfs_root / "usr" / "lib" / "libc.so.6",
        lfs_root / "usr" / "lib" / "libstdc++.so.6",
        lfs_root / "lib64" / "ld-linux-x86-64.so.2",
        lfs_root / "tools" / TARGET_TRIPLET / "include" / "c++" / GCC_VERSION / "iostream",
    )
    missing_sys = [str(p) for p in sysroot_req if not (p.exists() or p.is_symlink())]
    la_leaks = [
        str(lfs_root / "usr" / "lib" / la)
        for la in ("libstdc++.la", "libstdc++exp.la", "libstdc++fs.la", "libsupc++.la")
        if (lfs_root / "usr" / "lib" / la).exists()
    ]
    if missing_sys or la_leaks:
        checks.append(
            CheckResult(
                "sysroot-layout",
                CheckStatus.FAIL,
                f"Missing sysroot files={missing_sys}, forbidden .la={la_leaks}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "sysroot-layout",
                CheckStatus.PASS,
                "Target sysroot headers, glibc, ld-linux, and libstdc++ present with zero .la files",
            )
        )

    # 3. Compile, link, readelf, and target-loader checks for C and C++
    dummy_c_src = artifacts_dir / f"{prefix_file}.c"
    dummy_c_src.write_text(_DUMMY_C_SOURCE, encoding="utf-8", newline="\n")
    dummy_cpp_src = artifacts_dir / f"{prefix_file}.cpp"
    dummy_cpp_src.write_text(_DUMMY_CPP_SOURCE, encoding="utf-8", newline="\n")

    if stage1_compat:
        if (lfs_root / "usr" / "lib" / "libgcc_s.so.1").is_file():
            checks.append(
                CheckResult(
                    "stage1-sysroot-libgcc_s",
                    CheckStatus.PASS,
                    "Stage 1 sysroot provides usr/lib/libgcc_s.so.1 for explicit -lgcc_s compat check",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "stage1-sysroot-libgcc_s",
                    CheckStatus.FAIL,
                    "Explicit --stage1-compat requested, but usr/lib/libgcc_s.so.1 is missing",
                )
            )
        test_cases = (
            ("stage1-sysroot-compat-cpp", gxx_bin, dummy_cpp_src, artifacts_dir / f"{prefix_file}-cpp", "furrbyte-cpp-ok", True),
        )
    else:
        test_cases = (
            ("c", gcc_bin, dummy_c_src, artifacts_dir / "dummy-c", "furrbyte-c-ok mb=16", False),
            ("cpp", gxx_bin, dummy_cpp_src, artifacts_dir / "dummy-cpp", "furrbyte-cpp-ok", True),
        )

    for label, compiler, src_file, out_bin, expected_stdout, is_cpp in test_cases:
        if not compiler.is_file():
            checks.append(CheckResult(f"compile-{label}", CheckStatus.FAIL, f"Compiler missing: {compiler}"))
            continue
        verbose_log = artifacts_dir / f"{prefix_file}-{label}.verbose.log"
        extra_link = ["-lgcc_s"] if stage1_compat else []
        comp_proc = subprocess.run(
            [str(compiler), "-v", "-Wl,--verbose", str(src_file), *extra_link, "-o", str(out_bin)],
            env=clean_env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        comp_output = comp_proc.stdout + (f"\n{comp_proc.stderr}" if comp_proc.stderr else "")
        verbose_log.write_text(comp_output, encoding="utf-8", newline="\n")

        if comp_proc.returncode != 0 or not out_bin.is_file():
            checks.append(
                CheckResult(
                    f"compile-{label}",
                    CheckStatus.FAIL,
                    f"{compiler.name} exited {comp_proc.returncode} (see {verbose_log})",
                )
            )
            continue

        link_analysis = analyze_verbose_compile_log(
            comp_output,
            lfs_root=str(lfs_root),
            target_triplet=TARGET_TRIPLET,
            is_cpp=is_cpp,
            tmpdir=str(ws / "tmp"),
        )
        link_id = f"{label}-link" if stage1_compat else f"link-isolation-{label}"
        elf_id = f"{label}-elf" if stage1_compat else f"elf-metadata-{label}"
        rt_id = f"{label}-runtime" if stage1_compat else f"runtime-target-loader-{label}"
        if link_analysis["valid"]:
            suffix = " (explicit Stage 1 sysroot -lgcc_s compat)" if stage1_compat else ""
            checks.append(
                CheckResult(
                    link_id,
                    CheckStatus.PASS,
                    f"{label.upper()} headers/CRT/libs isolated inside {lfs_root}{suffix}",
                    link_analysis,
                )
            )
        else:
            checks.append(
                CheckResult(
                    link_id,
                    CheckStatus.FAIL,
                    "; ".join(link_analysis["errors"]),
                    link_analysis,
                )
            )

        if readelf_bin.is_file():
            hdr_out = subprocess.run(
                [str(readelf_bin), "-h", str(out_bin)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            int_out = subprocess.run(
                [str(readelf_bin), "-l", str(out_bin)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            dyn_out = subprocess.run(
                [str(readelf_bin), "-d", str(out_bin)], env=clean_env, capture_output=True, text=True, check=False
            ).stdout
            elf_analysis = analyze_readelf_output(
                hdr_out, int_out, dyn_out, workspace_root=str(ws)
            )
            if elf_analysis["valid"]:
                checks.append(
                    CheckResult(
                        elf_id,
                        CheckStatus.PASS,
                        f"ELF64 x86-64 PT_INTERP={elf_analysis['interpreter']} NEEDED={elf_analysis['needed']}",
                        elf_analysis,
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        elf_id,
                        CheckStatus.FAIL,
                        "; ".join(elf_analysis["errors"]),
                        elf_analysis,
                    )
                )

        if target_ld.is_file():
            lib_dir = str(lfs_root / "usr" / "lib")
            list_proc = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, "--list", str(out_bin)],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            list_analysis = analyze_loader_list_output(list_proc.stdout, lfs_root=str(lfs_root))
            exec_proc = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, str(out_bin)],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            exec_stdout = exec_proc.stdout.strip()
            if list_proc.returncode == 0 and list_analysis["valid"] and exec_proc.returncode == 0 and expected_stdout in exec_stdout:
                checks.append(
                    CheckResult(
                        rt_id,
                        CheckStatus.PASS,
                        f"Target loader executed '{out_bin.name}': stdout='{exec_stdout}', DSOs={list_analysis['resolved']}",
                        {"resolved_dsos": list_analysis["resolved"], "stdout": exec_stdout},
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        rt_id,
                        CheckStatus.FAIL,
                        (
                            f"Target loader check failed (list_rc={list_proc.returncode}, exec_rc={exec_proc.returncode}, "
                            f"stdout={exec_stdout!r}, errors={list_analysis['errors']})"
                        ),
                    )
                )

        artifacts_meta[label] = {
            "source": str(src_file),
            "binary": str(out_bin),
            "sha256": _sha256_file(out_bin),
            "verbose_log": str(verbose_log),
        }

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
        host_tool_deps=host_tool_deps,
        log_path=str(log_path),
    )

    banner = (
        "Furrbyte Stage 1 Sysroot -lgcc_s Compatibility Report"
        if stage1_compat
        else "Furrbyte M1.2 Toolchain Verification Report"
    )
    log_lines = [
        f"{banner} ({datetime.now(timezone.utc).isoformat()})",
        f"Status: {'PASS' if passed else 'FAIL'}",
        f"Workspace: {ws}",
        f"LFS Sysroot: {lfs_root}",
        f"Cross-Tools: {tools_root}",
        f"Target Triplet: {TARGET_TRIPLET}",
        "",
        "Checks:",
        *[f"  [{c.status.value:4s}] {c.id}: {c.summary}" for c in checks],
        "",
        f"Summary: {summary}",
    ]
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8", newline="\n")
    json_report_path.write_text(
        json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report

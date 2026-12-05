"""Command-line interface for furrbyte_build."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from furrbyte_build.host_check import run_host_check
from furrbyte_build.m2_builder import (
    DEFAULT_BASE_PACKAGES,
    DEFAULT_M2_JOBS,
    build_package,
    compare_m2_manifests,
    fetch_package_sources,
    pack_m2_staging_to_fur,
    resolve_package_dag,
)
from furrbyte_build.manifest import validate_manifests
from furrbyte_build.system_builder import (
    DEFAULT_CHROOT_JOBS,
    STAGE2_NAME,
    STAGE3_NAME,
    STAGE4_NAME,
    build_stage,
    verify_base_system,
    verify_chroot_env,
    verify_native_compiler,
)
from furrbyte_build.temp_tools import DEFAULT_TEMP_TOOLS_JOBS, build_temp_tools, verify_temp_tools
from furrbyte_build.toolchain import DEFAULT_JOBS, build_toolchain, verify_toolchain
from furrbyte_build.verify import fetch_sources, verify_sources
from furrbyte_build.workspace import init_workspace, validate_workspace


def _find_repo_root(start: Path | None = None) -> Path:
    """Locate repository root relative to package directory or current working directory."""
    here = (start or Path(__file__)).resolve()
    for candidate in [here, *here.parents]:
        if (candidate / ".git").exists() or (candidate / "pyproject.toml").is_file():
            return candidate
    return Path.cwd().resolve()


def _write_report(report_path: Path | None, payload: dict) -> None:
    """Persist structured JSON report if `--report` was specified."""
    if report_path is None:
        return
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def build_parser() -> argparse.ArgumentParser:
    """Create top-level argparse parser with M1 validation subcommands."""
    repo_root = _find_repo_root()
    default_sources = repo_root / "bootstrap" / "manifests" / "sources.lock"
    default_plan = repo_root / "build" / "manifests" / "m1-build-plan.toml"
    default_keyring = repo_root / "bootstrap" / "manifests" / "keyrings"

    parser = argparse.ArgumentParser(
        prog="furrbyte_build",
        description="Furrbyte Linux M1 host, workspace, manifest, and source verification CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # host-check
    p_host = subparsers.add_parser("host-check", help="Validate build host readiness for M1.")
    p_host.add_argument("--workspace", type=Path, default=None, help="Optional workspace path to check free space.")
    p_host.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_host.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # manifest-check
    p_man = subparsers.add_parser("manifest-check", help="Validate sources.lock and m1-build-plan.toml DAG.")
    p_man.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_man.add_argument("--plan", type=Path, default=default_plan, help="Path to m1-build-plan.toml.")
    p_man.add_argument("--sources-only", action="store_true", help="Validate a standalone source lock.")
    p_man.add_argument("--print-order", action="store_true", help="Print deterministic topological build order.")
    p_man.add_argument(
        "--require-all-pinned",
        action="store_true",
        help="Fail with exit 2 if any source has verification_status='pending-pin'.",
    )
    p_man.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_man.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-sources
    p_ver = subparsers.add_parser("verify-sources", help="Fail-closed SHA-256 and GPG verification.")
    p_ver.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_ver.add_argument("--sources-dir", type=Path, required=True, help="Directory holding downloaded archives.")
    p_ver.add_argument("--verify-signatures", action="store_true", default=True, help="Verify configured GPG signatures (default).")
    p_ver.add_argument("--keyring-dir", type=Path, default=default_keyring, help="Public key directory (*.asc).")
    p_ver.add_argument("--gpg-binary", type=str, default=None, help="Explicit path to gpg executable.")
    p_ver.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_ver.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # fetch-sources
    p_fetch = subparsers.add_parser("fetch-sources", help="Safely download HTTPS upstream archives and signatures.")
    p_fetch.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_fetch.add_argument("--sources-dir", type=Path, required=True, help="Destination directory inside workspace.")
    p_fetch.add_argument("--skip-signatures", action="store_true", help="Do not download detached signature files.")
    p_fetch.add_argument("--force", action="store_true", help="Re-download existing files.")
    p_fetch.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_fetch.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # workspace-check
    p_ws = subparsers.add_parser("workspace-check", help="Validate and optionally initialize isolated workspace.")
    p_ws.add_argument("--workspace", type=Path, required=True, help="Target build workspace outside Git.")
    p_ws.add_argument("--repo-root", type=Path, default=repo_root, help="Repository root to guard against.")
    p_ws.add_argument("--init", action="store_true", help="Create subdirectories and workspace-manifest.json.")
    p_ws.add_argument("--min-free-gib", type=float, default=40.0, help="Recommended minimum free GiB.")
    p_ws.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_ws.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # build-toolchain
    p_bt = subparsers.add_parser("build-toolchain", help="Build Stage 0 M1.2 cross-toolchain (LFS Chapter 5).")
    p_bt.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace outside Git.")
    p_bt.add_argument("--jobs", type=int, default=DEFAULT_JOBS, help=f"Parallel make jobs (default: {DEFAULT_JOBS}).")
    p_bt.add_argument("--step", type=str, default=None, help="Re-run a single M1.2 step (requires valid deps).")
    p_bt.add_argument("--force", action="store_true", help="Rebuild even if input fingerprint stamp matches.")
    p_bt.add_argument("--keep-build-dir", action="store_true", help="Keep unpacked source/build trees after success.")
    p_bt.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_bt.add_argument("--plan", type=Path, default=default_plan, help="Path to m1-build-plan.toml.")
    p_bt.add_argument("--keyring-dir", type=Path, default=default_keyring, help="Public key directory (*.asc).")
    p_bt.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_bt.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-toolchain
    p_vt = subparsers.add_parser("verify-toolchain", help="Verify built M1.2 cross-toolchain and ELF isolation.")
    p_vt.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace.")
    p_vt.add_argument(
        "--stage1-compat",
        action="store_true",
        help="Run separate Stage 0 g++ <-> Stage 1 libgcc_s.so.1 compatibility check under artifacts/m1.3/.",
    )
    p_vt.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_vt.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # build-temp-tools
    p_btt = subparsers.add_parser("build-temp-tools", help="Build Stage 1 M1.3 temporary tools (LFS Chapter 6).")
    p_btt.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace outside Git.")
    p_btt.add_argument("--jobs", type=int, default=DEFAULT_TEMP_TOOLS_JOBS, help=f"Parallel make jobs (default: {DEFAULT_TEMP_TOOLS_JOBS}).")
    p_btt.add_argument("--step", type=str, default=None, help="Re-run a single M1.3 step (requires valid deps).")
    p_btt.add_argument("--force", action="store_true", help="Rebuild even if input fingerprint stamp matches.")
    p_btt.add_argument("--keep-build-dir", action="store_true", help="Keep unpacked source/build trees after success.")
    p_btt.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_btt.add_argument("--plan", type=Path, default=default_plan, help="Path to m1-build-plan.toml.")
    p_btt.add_argument("--keyring-dir", type=Path, default=default_keyring, help="Public key directory (*.asc).")
    p_btt.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_btt.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-temp-tools
    p_vtt = subparsers.add_parser("verify-temp-tools", help="Verify built Stage 1 binaries, symlinks, and target loader.")
    p_vtt.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace.")
    p_vtt.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_vtt.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    for cmd_name, cmd_help in (
        ("build-stage2", "Build Stage 2 chroot temporary tools (LFS Chapter 7)."),
        ("build-base-system", "Build Stage 3 native Furrbyte base system (LFS Chapter 8)."),
        ("build-kernel-boot", "Build Stage 4 Linux 6.18.10 kernel, rootfs config, and GPT UEFI image."),
    ):
        p_st = subparsers.add_parser(cmd_name, help=cmd_help)
        p_st.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace outside Git.")
        p_st.add_argument("--jobs", type=int, default=DEFAULT_CHROOT_JOBS, help=f"Parallel jobs (default: {DEFAULT_CHROOT_JOBS}).")
        p_st.add_argument("--step", type=str, default=None, help="Re-run a single step within this stage.")
        p_st.add_argument("--force", action="store_true", help="Rebuild even if input fingerprint stamp matches.")
        p_st.add_argument("--keep-build-dir", action="store_true", help="Keep unpacked source/build trees after success.")
        p_st.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
        p_st.add_argument("--plan", type=Path, default=default_plan, help="Path to m1-build-plan.toml.")
        p_st.add_argument("--keyring-dir", type=Path, default=default_keyring, help="Public key directory (*.asc).")
        p_st.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
        p_st.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-base-system
    p_vbs = subparsers.add_parser("verify-base-system", help="Verify Stage 3 rootfs ELFs, FHS layout, and target DSOs.")
    p_vbs.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace.")
    p_vbs.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_vbs.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-chroot-env
    p_vce = subparsers.add_parser("verify-chroot-env", help="Verify rootless podman-unshare chroot environment.")
    p_vce.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace.")
    p_vce.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_vce.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # verify-native-compiler
    p_vnc = subparsers.add_parser("verify-native-compiler", help="Verify native /usr/bin/gcc and g++ inside chroot.")
    p_vnc.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace.")
    p_vnc.add_argument("--stage", type=str, default="stage2", help="Stage label for saved logs/artifacts.")
    p_vnc.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_vnc.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # fetch-package-sources (M2)
    p_fps = subparsers.add_parser("fetch-package-sources", help="Fetch only declared upstream sources for an M2 recipe.")
    p_fps.add_argument("--recipe", type=Path, required=True, help="Path to package recipe.toml.")
    p_fps.add_argument("--sources-dir", type=Path, required=True, help="Destination sources directory.")
    p_fps.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_fps.add_argument("--force", action="store_true", help="Re-download existing files.")
    p_fps.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_fps.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # build-package (M2)
    p_bp = subparsers.add_parser("build-package", help="Build a single M2 package inside offline ro-rootfs sandbox.")
    p_bp.add_argument("--recipe", type=Path, required=True, help="Path to package recipe.toml.")
    p_bp.add_argument("--workspace", type=Path, required=True, help="Isolated ext4 build workspace outside Git.")
    p_bp.add_argument("--rootfs", type=Path, default=None, help="Target rootfs path (default: <ws>/work/rootfs-m2-base).")
    p_bp.add_argument("--output-dir", type=Path, default=None, help="External package output dir (default: <ws>/artifacts/m2/packages).")
    p_bp.add_argument("--jobs", type=int, default=DEFAULT_M2_JOBS, help=f"Parallel jobs (default: {DEFAULT_M2_JOBS}).")
    p_bp.add_argument("--no-cache", action="store_true", help="Force true clean build without reusing M2 cache.")
    p_bp.add_argument("--build-id", type=str, default=None, help="Deterministic run identifier.")
    p_bp.add_argument("--sources", type=Path, default=default_sources, help="Path to sources.lock.")
    p_bp.add_argument("--keyring-dir", type=Path, default=default_keyring, help="Public key directory (*.asc).")
    p_bp.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_bp.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # compare-m2-builds (M2)
    p_cmp = subparsers.add_parser("compare-m2-builds", help="Compare two M2 file-manifest.json outputs.")
    p_cmp.add_argument("manifest_a", type=Path, help="First file-manifest.json.")
    p_cmp.add_argument("manifest_b", type=Path, help="Second file-manifest.json.")
    p_cmp.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_cmp.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # pack-package (M3.0 Python -> Rust furpkg handoff)
    p_pack = subparsers.add_parser("pack-package", help="Pack an M2 staging directory into .fur via Rust furpkg.")
    p_pack.add_argument("--recipe", type=Path, required=True, help="Path to package recipe.toml.")
    p_pack.add_argument("--staging", type=Path, required=True, help="M2 staging directory.")
    p_pack.add_argument("--output", type=Path, required=True, help="Output .fur archive path.")
    p_pack.add_argument("--furpkg", type=Path, required=True, help="Path to compiled furpkg binary.")
    p_pack.add_argument("--sign-key", type=Path, default=None, help="Optional dev Ed25519 private key JSON.")
    p_pack.add_argument("--no-runtime-deps", action="store_true", help="Omit recipe runtime dependencies (standalone M3.0 test mode).")
    p_pack.add_argument("--json", action="store_true", help="Output JSON report to stdout.")
    p_pack.add_argument("--report", type=Path, default=None, help="Write JSON report to file.")

    # package-dag (M2-EXT package dependency graph)
    p_dag = subparsers.add_parser("package-dag", help="Resolve M2 package build/runtime dependency DAG.")
    p_dag.add_argument("--packages-dir", type=Path, default=repo_root / "packages", help="Root packages/ directory.")
    p_dag.add_argument("--target", action="append", default=None, help="Specific package target(s) to resolve.")
    p_dag.add_argument(
        "--provided",
        action="append",
        default=list(DEFAULT_BASE_PACKAGES),
        help="Base bootstrap packages already present in target rootfs.",
    )
    p_dag.add_argument("--json", action="store_true", help="Output JSON report to stdout.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning 0 on success and 2 on validation/verification failure."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "host-check":
        report = run_host_check(workspace=args.workspace)
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Host Check: {'PASS' if report.passed else 'FAIL'} ({report.host_os} {report.architecture})")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"Summary: {report.summary}")
        return 0 if report.passed else 2

    if args.command == "manifest-check":
        report = validate_manifests(args.sources, None if args.sources_only else args.plan)
        pinned_ok = (not args.require_all_pinned) or (report.pending_pin_sources == 0)
        ok = report.valid and pinned_ok
        payload = report.to_dict()
        payload["require_all_pinned_satisfied"] = pinned_ok
        _write_report(args.report, payload)

        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Manifest Check: {'PASS' if ok else 'FAIL'}")
            print(
                f"  Sources: {report.total_sources} total "
                f"({report.pinned_sources} pinned, {report.pending_pin_sources} pending-pin)"
            )
            print(f"  Build DAG: {report.total_steps} steps across {len(report.stages)} stages")
            for warn in report.warnings:
                print(f"  [WARN] {warn}")
            for err in report.errors:
                print(f"  [FAIL] {err}")
            if args.require_all_pinned and report.pending_pin_sources > 0:
                print(
                    f"  [FAIL] --require-all-pinned set, but {report.pending_pin_sources} sources are pending-pin"
                )
            if args.print_order and report.build_order:
                print("  Topological Build Order:")
                for idx, step_id in enumerate(report.build_order, start=1):
                    print(f"    {idx:2d}. {step_id}")
        return 0 if ok else 2

    if args.command == "verify-sources":
        report = verify_sources(
            args.sources,
            args.sources_dir,
            verify_signatures=args.verify_signatures,
            keyring_dir=args.keyring_dir,
            gpg_binary=args.gpg_binary,
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Verify Sources: {'PASS' if report.passed else 'FAIL'}")
            print(
                f"  Sources dir: {report.sources_dir} "
                f"(passed={report.passed_count}, failed={report.failed_count}, total={report.total})"
            )
            for err in report.manifest_errors:
                print(f"  [FAIL] manifest: {err}")
            for item in report.results:
                print(f"  [{item.status.value:4s}] {item.id} ({item.filename}): {item.reason}")
        return 0 if report.passed else 2

    if args.command == "fetch-sources":
        report = fetch_sources(
            args.sources,
            args.sources_dir,
            include_signatures=not args.skip_signatures,
            force=args.force,
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Fetch Sources: {'PASS' if report.passed else 'FAIL'}")
            print(
                f"  Sources dir: {report.sources_dir} "
                f"(ok={report.succeeded_count}, failed={report.failed_count}, total={report.total})"
            )
            for item in report.items:
                print(f"  [{item.status.value:4s}] {item.id} ({item.filename}): {item.message}")
        return 0 if report.passed else 2

    if args.command == "workspace-check":
        if args.init:
            result = init_workspace(args.workspace, args.repo_root, min_free_gib=args.min_free_gib)
        else:
            result = validate_workspace(args.workspace, args.repo_root, min_free_gib=args.min_free_gib)
        payload = result.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Workspace Check: {'PASS' if result.valid else 'FAIL'}")
            print(f"  Workspace: {result.workspace_path}")
            print(f"  Repo Root: {result.repo_root}")
            if result.initialized:
                print(f"  Initialized: True ({result.manifest_path})")
            for warn in result.warnings:
                print(f"  [WARN] {warn}")
            for err in result.errors:
                print(f"  [FAIL] {err}")
        return 0 if result.valid else 2

    if args.command == "build-toolchain":
        report = build_toolchain(
            args.workspace,
            args.sources,
            args.plan,
            args.keyring_dir,
            jobs=args.jobs,
            step_only=args.step,
            force=args.force,
            keep_build_dir=args.keep_build_dir,
            repo_root=_find_repo_root(),
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Build Toolchain (M1.2): {'PASS' if report.passed else 'FAIL'}")
            print(f"  Workspace: {report.workspace}")
            print(f"  LFS Sysroot: {report.lfs_root}")
            print(f"  Cross-Tools: {report.tools_root}")
            print(f"  Manifest: {report.manifest_path}")
            for err in report.errors:
                print(f"  [FAIL] {err}")
            for st in report.steps:
                tag = st.status.upper()
                print(f"  [{tag:7s}] {st.step_id}: {st.message}")
        return 0 if report.passed else 2

    if args.command == "verify-toolchain":
        report = verify_toolchain(args.workspace, stage1_compat=args.stage1_compat)
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            title = (
                "Verify Stage 1 Sysroot Compat (M1.3 -lgcc_s)"
                if args.stage1_compat
                else "Verify Toolchain (M1.2)"
            )
            print(f"{title}: {'PASS' if report.passed else 'FAIL'}")
            print(f"  LFS Sysroot: {report.lfs_root}")
            print(f"  Cross-Tools: {report.tools_root}")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"  Summary: {report.summary}")
            print(f"  Log: {report.log_path}")
        return 0 if report.passed else 2

    if args.command == "build-temp-tools":
        report = build_temp_tools(
            args.workspace,
            args.sources,
            args.plan,
            args.keyring_dir,
            jobs=args.jobs,
            step_only=args.step,
            force=args.force,
            keep_build_dir=args.keep_build_dir,
            repo_root=_find_repo_root(),
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Build Temp Tools (M1.3): {'PASS' if report.passed else 'FAIL'}")
            print(f"  Workspace: {report.workspace}")
            print(f"  LFS Sysroot: {report.lfs_root}")
            print(f"  Manifest: {report.manifest_path}")
            for err in report.errors:
                print(f"  [FAIL] {err}")
            for st in report.steps:
                tag = st.status.upper()
                print(f"  [{tag:7s}] {st.step_id}: {st.message}")
        return 0 if report.passed else 2

    if args.command == "verify-temp-tools":
        report = verify_temp_tools(args.workspace)
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Verify Temp Tools (M1.3): {'PASS' if report.passed else 'FAIL'}")
            print(f"  LFS Sysroot: {report.lfs_root}")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"  Summary: {report.summary}")
            print(f"  Log: {report.log_path}")
        return 0 if report.passed else 2

    stage_by_cmd = {
        "build-stage2": STAGE2_NAME,
        "build-base-system": STAGE3_NAME,
        "build-kernel-boot": STAGE4_NAME,
    }
    if args.command in stage_by_cmd:
        stage_name = stage_by_cmd[args.command]
        report = build_stage(
            stage_name,
            args.workspace,
            args.sources,
            args.plan,
            args.keyring_dir,
            jobs=args.jobs,
            step_only=args.step,
            force=args.force,
            keep_build_dir=args.keep_build_dir,
            repo_root=_find_repo_root(),
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"{args.command} ({stage_name}): {'PASS' if report.passed else 'FAIL'}")
            print(f"  Workspace: {report.workspace}")
            print(f"  LFS Rootfs: {report.lfs_root}")
            print(f"  Manifest: {report.manifest_path}")
            for err in report.errors:
                print(f"  [FAIL] {err}")
            for st in report.steps:
                tag = st.status.upper()
                print(f"  [{tag:7s}] {st.step_id}: {st.message}")
        return 0 if report.passed else 2

    if args.command == "verify-base-system":
        report = verify_base_system(args.workspace)
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Verify Base System (Stage 3): {'PASS' if report.passed else 'FAIL'}")
            print(f"  LFS Rootfs: {report.lfs_root}")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"  Summary: {report.summary}")
            print(f"  Log: {report.log_path}")
        return 0 if report.passed else 2

    if args.command == "verify-chroot-env":
        report = verify_chroot_env(args.workspace, repo_root=_find_repo_root())
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Verify Chroot Env (Stage 2): {'PASS' if report.passed else 'FAIL'}")
            print(f"  LFS Rootfs: {report.lfs_root}")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"  Summary: {report.summary}")
            print(f"  Log: {report.log_path}")
        return 0 if report.passed else 2

    if args.command == "verify-native-compiler":
        report = verify_native_compiler(args.workspace, stage_label=args.stage, repo_root=_find_repo_root())
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Verify Native Compiler ({args.stage}): {'PASS' if report.passed else 'FAIL'}")
            print(f"  LFS Rootfs: {report.lfs_root}")
            for chk in report.checks:
                print(f"  [{chk.status.value:4s}] {chk.id}: {chk.summary}")
            print(f"  Summary: {report.summary}")
            print(f"  Log: {report.log_path}")
        return 0 if report.passed else 2

    if args.command == "fetch-package-sources":
        payload = fetch_package_sources(args.recipe, args.sources, args.sources_dir, force=args.force)
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Fetch Package Sources: {'PASS' if payload['passed'] else 'FAIL'} (ok={payload['succeeded_count']}/{payload['total']})")
        return 0 if payload["passed"] else 2

    if args.command == "build-package":
        report = build_package(
            args.recipe,
            args.workspace,
            args.sources,
            args.keyring_dir,
            rootfs=args.rootfs,
            output_dir=args.output_dir,
            jobs=args.jobs,
            no_cache=args.no_cache,
            build_id=args.build_id,
            repo_root=_find_repo_root(),
        )
        payload = report.to_dict()
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Build Package ({report.package_id}): {'PASS' if report.passed else 'FAIL'}")
            print(f"  Run ID: {report.run_id}")
            print(f"  Cache Hit: {report.cache_hit} (key={report.cache_key[:16]}...)")
            print(f"  Staging: {report.staging_dir}")
            print(f"  Manifest: {report.manifest_path} (sha256={report.manifest_sha256})")
            print(f"  Report: {report.report_path}")
            print(f"  Logs: {report.log_dir}")
            for err in report.errors:
                print(f"  [FAIL] {err}")
        return 0 if report.passed else 2

    if args.command == "compare-m2-builds":
        payload = compare_m2_manifests(args.manifest_a, args.manifest_b)
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"Compare M2 Builds: {'IDENTICAL' if payload['reproducible_bit_for_bit'] else 'DIFFS_FOUND'} "
                f"(identical={payload['identical_count']}/{payload['total_paths']}, "
                f"sha256_diffs={payload['sha256_diff_count']}, meta_diffs={payload['metadata_diff_count']})"
            )
        return 0 if payload["reproducible_bit_for_bit"] else 2

    if args.command == "pack-package":
        payload = pack_m2_staging_to_fur(
            args.recipe,
            args.staging,
            args.output,
            furpkg_bin=args.furpkg,
            sign_key=args.sign_key,
            include_runtime_deps=not args.no_runtime_deps,
        )
        _write_report(args.report, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"Pack Package ({payload['package_id']}): PASS -> {payload['output_path']} "
                f"(files={payload['file_count']}, sha256={payload['archive_sha256']})"
            )
        return 0

    if args.command == "package-dag":
        payload = resolve_package_dag(
            args.packages_dir,
            targets=args.target,
            known_provided=set(args.provided or []),
        )
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Package DAG: {'PASS' if payload['valid'] else 'FAIL'} ({len(payload['build_order'])} packages)")
            for idx, name in enumerate(payload["build_order"], start=1):
                print(f"  {idx:2d}. {name}")
            for err in payload["errors"]:
                print(f"  [FAIL] {err}")
        return 0 if payload["valid"] else 2

    return 2

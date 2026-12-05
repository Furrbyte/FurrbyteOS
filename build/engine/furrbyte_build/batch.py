"""Build and pack a recipe closure with read-only dependency layers."""

import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

from .m2_builder import (
    DEFAULT_BASE_PACKAGES, build_package, fetch_package_sources, load_package_recipe, pack_m2_staging_to_fur,
    resolve_package_dag,
)
from .toolchain import _find_repo_root
from .workspace import safe_resolve_under, validate_workspace


@contextmanager
def dependency_root(base, stages, temp_dir):
    if not stages:
        yield base
        return
    with tempfile.TemporaryDirectory(dir=temp_dir) as mountpoint:
        # Give layers simple names so punctuation in workspace paths cannot
        # become overlayfs mount options. First lowerdir takes precedence.
        with tempfile.TemporaryDirectory(dir="/tmp") as layer_dir:
            layers = []
            for index, source in enumerate([*reversed(stages), base]):
                alias = Path(layer_dir) / str(index)
                alias.symlink_to(source, target_is_directory=True)
                layers.append(str(alias))
            subprocess.run(["mount", "-t", "overlay", "overlay", "-o", "ro,lowerdir=" + ":".join(layers), mountpoint], check=True)
            try:
                yield Path(mountpoint)
            finally:
                subprocess.run(["umount", mountpoint], check=True)


def main():
    repo = _find_repo_root()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="*")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path)
    parser.add_argument("--furpkg", type=Path)
    parser.add_argument("--provided", action="append", default=list(DEFAULT_BASE_PACKAGES))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--fetch", action="store_true", help="Fetch missing inputs before offline recipe phases")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--sign-key", type=Path, help="Optional signing key for the host packaging step")
    args = parser.parse_args()
    ws = args.workspace.resolve()
    check = validate_workspace(ws, repo)
    if not check.valid or args.jobs < 1:
        parser.error("; ".join(check.errors) or "--jobs must be positive")
    base = (args.rootfs or ws / "work/rootfs-m2-base").resolve(strict=True)
    furpkg = (args.furpkg or ws / "artifacts/m3/furpkg").resolve(strict=True)
    plan = resolve_package_dag(repo / "packages", args.targets, known_provided=set(args.provided))
    if not plan["valid"]:
        parser.error("; ".join(plan["errors"]))
    artifacts = safe_resolve_under(ws, "artifacts/m2/batches")
    artifacts.mkdir(parents=True, exist_ok=True)
    run = uuid4().hex
    tmp = safe_resolve_under(ws, "tmp")
    tmp.mkdir(exist_ok=True)
    lock = repo / "bootstrap/manifests/sources.lock"
    keyring = repo / "bootstrap/manifests/keyrings"
    reports = {}
    closure = {}
    packages = {}
    with (artifacts / ".lock").open("a") as guard, tempfile.TemporaryDirectory(dir=artifacts) as work:
        fcntl.flock(guard, fcntl.LOCK_EX)
        candidate = Path(work) / "archives"
        candidate.mkdir()
        for name in plan["build_order"]:
            path = Path(plan["recipe_paths"][name])
            recipe = load_package_recipe(path)
            if args.fetch:
                fetched = fetch_package_sources(path, lock, ws / "sources")
                if not fetched["passed"]:
                    raise RuntimeError(f"Failed to fetch {name}: {fetched}")
            parents = plan["dependencies"][name]
            closure[name] = set(parents).union(*(closure[parent] for parent in parents))
            deps = {dep: report for dep, report in reports.items() if dep in closure[name]}
            with dependency_root(base, [r.staging_dir for r in deps.values()], tmp) as root:
                report = build_package(path, ws, lock, keyring, rootfs=root, jobs=args.jobs,
                                       build_id=run, no_cache=args.no_cache,
                                       dependency_manifests={dep: r.manifest_sha256 for dep, r in deps.items()})
            if not report.passed:
                raise RuntimeError(f"{name}: {'; '.join(report.errors)} (logs: {report.log_dir})")
            reports[name] = report
            filename = f"{name}-{recipe.version}-{recipe.release}-{recipe.arch}.fur"
            packed = pack_m2_staging_to_fur(path, Path(report.staging_dir), candidate / filename,
                                            furpkg_bin=furpkg, sign_key=args.sign_key)
            packages[name] = {"archive": filename, "sha256": packed["archive_sha256"],
                              "manifest": report.manifest_sha256, "dependencies": list(deps),
                              "cache_hit": report.cache_hit}
            print(f"{name}: {filename}", flush=True)
        (candidate / "batch.json").write_text(json.dumps(packages, indent=2) + "\n", encoding="utf-8")
        destination = artifacts / run
        candidate.rename(destination)
        print(destination)


if __name__ == "__main__":
    main()

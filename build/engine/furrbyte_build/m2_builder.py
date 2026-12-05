"""Minimal M2 package build pipeline: recipe validation, offline ro-rootfs sandbox, staging, manifest, and cache."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
from subprocess import run as _run_recipe
import subprocess
import time
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from furrbyte_build.manifest import load_sources_lock
from furrbyte_build.models import CheckStatus, SourceEntry, StepPhaseResult
from furrbyte_build.system_builder import _host_unshare_rm_tree
from furrbyte_build.toolchain import _find_repo_root, _sha256_file, analyze_loader_list_output, analyze_readelf_output
from furrbyte_build.verify import compute_sha256, fetch_sources, verify_sources
from furrbyte_build.workspace import safe_resolve_under, validate_workspace

DEFAULT_M2_JOBS = 20
DEFAULT_BASE_PACKAGES = ("glibc", "bash", "gcc", "make", "sed", "zstd")
DEFAULT_HARDENING_CFLAGS = "-O2 -pipe -D_FORTIFY_SOURCE=2 -fstack-clash-protection -fcf-protection=full"
DEFAULT_HARDENING_CXXFLAGS = DEFAULT_HARDENING_CFLAGS
DEFAULT_HARDENING_LDFLAGS = "-Wl,-z,relro,-z,now"
_VALID_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+._-]*$")
_VALID_ARCHES = {"x86_64", "noarch"}

_M2_SANDBOX_SCRIPT = r"""
set -euo pipefail
ROOTFS_HOST="$1"
INPUTS_HOST="$2"
BUILD_HOST="$3"
STAGING_HOST="$4"
RECIPE_HOST="$5"
JOBS="$6"
RECIPE_SCRIPT="$7"
PHASE="$8"
SDE="$9"
HARDEN_CFLAGS="${10:-}"
HARDEN_CXXFLAGS="${11:-}"
HARDEN_LDFLAGS="${12:-}"

SANDBOX_BASE="$(mktemp -d "${TMPDIR:-/tmp}/furrbyte-m2-root.XXXXXX")"
mount -t tmpfs -o mode=0755 tmpfs "$SANDBOX_BASE"

# Bind target rootfs entries read-only into sandbox root without mutating $ROOTFS_HOST
for item in "$ROOTFS_HOST"/*; do
  name="$(basename -- "$item")"
  case "$name" in
    dev|proc|sys|run|tmp|sources|build|staging|recipe|recipes|test-sources|tools)
      continue
      ;;
  esac
  if [ -L "$item" ]; then
    ln -s "$(readlink "$item")" "$SANDBOX_BASE/$name"
  elif [ -d "$item" ]; then
    mkdir -p "$SANDBOX_BASE/$name"
    mount --bind "$item" "$SANDBOX_BASE/$name"
    mount -o remount,ro,bind "$SANDBOX_BASE/$name"
  elif [ -e "$item" ]; then
    touch "$SANDBOX_BASE/$name"
    mount --bind "$item" "$SANDBOX_BASE/$name"
    mount -o remount,ro,bind "$SANDBOX_BASE/$name"
  fi
done

for d in dev proc sys run tmp sources build staging recipe; do
  mkdir -p "$SANDBOX_BASE/$d"
done

# Lock sandbox / directory itself read-only while leaving writable submounts rw
mount -o remount,ro "$SANDBOX_BASE"

mount -t tmpfs -o mode=0755 tmpfs "$SANDBOX_BASE/dev"
mkdir -p "$SANDBOX_BASE/dev/pts" "$SANDBOX_BASE/dev/shm"
for n in null zero full random urandom tty; do
  touch "$SANDBOX_BASE/dev/$n"
  mount --bind "/dev/$n" "$SANDBOX_BASE/dev/$n"
done
ln -sf /proc/self/fd "$SANDBOX_BASE/dev/fd"
ln -sf /proc/self/fd/0 "$SANDBOX_BASE/dev/stdin"
ln -sf /proc/self/fd/1 "$SANDBOX_BASE/dev/stdout"
ln -sf /proc/self/fd/2 "$SANDBOX_BASE/dev/stderr"
mount -t devpts devpts "$SANDBOX_BASE/dev/pts" -o newinstance,ptmxmode=0666,mode=0620,gid=5
ln -sf pts/ptmx "$SANDBOX_BASE/dev/ptmx"
mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$SANDBOX_BASE/dev/shm"
mount -t tmpfs -o mode=1777 tmpfs "$SANDBOX_BASE/tmp"
mount -t proc proc "$SANDBOX_BASE/proc"
mount -t sysfs -o ro,nosuid,nodev,noexec sysfs "$SANDBOX_BASE/sys"
mount -t tmpfs -o mode=0755 tmpfs "$SANDBOX_BASE/run"

# Read-only verified inputs & recipe; ONLY /build and /staging are writable persistent workspace mounts
mount --bind "$INPUTS_HOST" "$SANDBOX_BASE/sources"
mount -o remount,ro,bind "$SANDBOX_BASE/sources"
mount --bind "$RECIPE_HOST" "$SANDBOX_BASE/recipe"
mount -o remount,ro,bind "$SANDBOX_BASE/recipe"
mount --bind "$BUILD_HOST" "$SANDBOX_BASE/build"
mount --bind "$STAGING_HOST" "$SANDBOX_BASE/staging"

ENV_EXTRA=()
[ -n "$HARDEN_CFLAGS" ] && ENV_EXTRA+=("CFLAGS=$HARDEN_CFLAGS")
[ -n "$HARDEN_CXXFLAGS" ] && ENV_EXTRA+=("CXXFLAGS=$HARDEN_CXXFLAGS")
[ -n "$HARDEN_LDFLAGS" ] && ENV_EXTRA+=("LDFLAGS=$HARDEN_LDFLAGS")

exec chroot "$SANDBOX_BASE" /usr/bin/env -i \
  HOME=/tmp \
  TMPDIR=/tmp \
  TERM=xterm-256color \
  LC_ALL=POSIX \
  FORCE_UNSAFE_CONFIGURE=1 \
  SOURCE_DATE_EPOCH="$SDE" \
  SOURCES_DIR=/sources \
  BUILD_DIR=/build \
  DESTDIR=/staging \
  RECIPE_DIR=/recipe \
  JOBS="$JOBS" \
  MAKEFLAGS="-j$JOBS" \
  PATH=/usr/bin:/usr/sbin \
  "${ENV_EXTRA[@]}" \
  /bin/bash --noprofile --norc "/recipe/${RECIPE_SCRIPT}" "$PHASE"
"""


@dataclass(slots=True)
class PackageRecipe:
    """Validated declarative M2 package recipe."""

    schema_version: int
    name: str
    version: str
    release: int
    arch: str
    license: str
    description: str
    homepage: str
    sources: list[str]
    patches: list[str]
    build_deps: list[str]
    runtime_deps: list[str]
    script: str
    phases: list[str]
    check_required: bool
    source_date_epoch: int
    default_owner: str
    default_group: str
    default_uid: int
    default_gid: int
    expected_files: list[str]
    elf_binaries: list[str]
    recipe_path: str
    recipe_sha256: str
    script_sha256: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return asdict(self)


@dataclass(slots=True)
class M2BuildReport:
    """Structured result of building (or reusing cache for) a single M2 package."""

    passed: bool
    package_id: str
    run_id: str
    cache_key: str
    cache_hit: bool
    workspace: str
    rootfs: str
    recipe_path: str
    staging_dir: str
    output_dir: str
    manifest_path: str
    report_path: str
    log_dir: str
    manifest_sha256: str
    phases: list[StepPhaseResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return {
            "schema_version": 1,
            "passed": self.passed,
            "package_id": self.package_id,
            "run_id": self.run_id,
            "cache_key": self.cache_key,
            "cache_hit": self.cache_hit,
            "workspace": self.workspace,
            "rootfs": self.rootfs,
            "recipe_path": self.recipe_path,
            "staging_dir": self.staging_dir,
            "output_dir": self.output_dir,
            "manifest_path": self.manifest_path,
            "report_path": self.report_path,
            "log_dir": self.log_dir,
            "manifest_sha256": self.manifest_sha256,
            "phases": [p.to_dict() for p in self.phases],
            "errors": list(self.errors),
            "provenance": self.provenance,
        }


def _validate_rel_member_path(rel: str, field_name: str) -> str:
    clean = rel.replace("\\", "/").lstrip("/")
    if not clean or ".." in Path(clean).parts:
        raise ValueError(f"Unsafe relative path in recipe '{field_name}': {rel!r}")
    return clean


def load_package_recipe(recipe_path: Path) -> PackageRecipe:
    """Parse and strictly validate a declarative `recipe.toml` and companion script."""
    resolved = recipe_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Recipe file not found: {resolved}")

    with open(resolved, "rb") as fh:
        raw = tomllib.load(fh)

    schema_version = raw.get("schema_version")
    if schema_version != 1:
        raise ValueError(f"Unsupported recipe schema_version: {schema_version!r} (expected 1)")

    pkg = raw.get("package", {})
    inputs = raw.get("inputs", {})
    deps = raw.get("dependencies", {})
    bld = raw.get("build", {})
    ver = raw.get("verification", {})
    for sec_name, sec in (("package", pkg), ("inputs", inputs), ("build", bld), ("verification", ver)):
        if not isinstance(sec, dict):
            raise ValueError(f"Expected [{sec_name}] table in {resolved}")

    name = str(pkg.get("name", "")).strip()
    version = str(pkg.get("version", "")).strip()
    release = pkg.get("release")
    arch = str(pkg.get("arch", "")).strip()
    license_id = str(pkg.get("license", "")).strip()
    description = str(pkg.get("description", "")).strip()
    homepage = str(pkg.get("homepage", "")).strip()

    if not name or not _VALID_NAME_RE.match(name):
        raise ValueError(f"Invalid package.name: {name!r}")
    if not version or "/" in version or "\\" in version:
        raise ValueError(f"Invalid package.version: {version!r}")
    if not isinstance(release, int) or release < 1:
        raise ValueError(f"Invalid package.release (expected int >= 1): {release!r}")
    if arch not in _VALID_ARCHES:
        raise ValueError(f"Unsupported package.arch: {arch!r} (allowed: {sorted(_VALID_ARCHES)})")
    if not license_id or not description:
        raise ValueError("Recipe must specify non-empty package.license and package.description")

    sources = [str(s) for s in inputs.get("sources", [])]
    patches = [str(p) for p in inputs.get("patches", [])]
    if not sources:
        raise ValueError("Recipe inputs.sources must list at least one source entry ID")

    build_deps = [str(d) for d in deps.get("build", [])] if isinstance(deps, dict) else []
    runtime_deps = [str(d) for d in deps.get("runtime", [])] if isinstance(deps, dict) else []

    script_rel = _validate_rel_member_path(str(bld.get("script", "build.sh")), "build.script")
    if "/" in script_rel:
        raise ValueError("build.script must reside inside the recipe directory without subdirectories")
    script_path = resolved.parent / script_rel
    if not script_path.is_file():
        raise ValueError(f"Declared build script does not exist: {script_path}")

    phases = [str(p) for p in bld.get("phases", ["prepare", "build", "check", "install"])]
    if not phases or any(p not in ("prepare", "build", "check", "install") for p in phases):
        raise ValueError(f"Invalid build.phases list: {phases!r}")
    check_required = bool(bld.get("check_required", True))
    sde = int(bld.get("source_date_epoch", 1744156800))
    default_owner = str(bld.get("default_owner", "root"))
    default_group = str(bld.get("default_group", "root"))
    default_uid = int(bld.get("default_uid", 0))
    default_gid = int(bld.get("default_gid", 0))

    expected_files = [_validate_rel_member_path(str(f), "verification.expected_files") for f in ver.get("expected_files", [])]
    elf_binaries = [_validate_rel_member_path(str(f), "verification.elf_binaries") for f in ver.get("elf_binaries", [])]
    if not expected_files:
        raise ValueError("verification.expected_files must specify at least one installed path")

    return PackageRecipe(
        schema_version=schema_version,
        name=name,
        version=version,
        release=release,
        arch=arch,
        license=license_id,
        description=description,
        homepage=homepage,
        sources=sources,
        patches=patches,
        build_deps=build_deps,
        runtime_deps=runtime_deps,
        script=script_rel,
        phases=phases,
        check_required=check_required,
        source_date_epoch=sde,
        default_owner=default_owner,
        default_group=default_group,
        default_uid=default_uid,
        default_gid=default_gid,
        expected_files=expected_files,
        elf_binaries=elf_binaries,
        recipe_path=str(resolved),
        recipe_sha256=_sha256_file(resolved),
        script_sha256=_sha256_file(script_path),
    )


def _filter_sources_lock_for_ids(sources_lock: Path, input_ids: list[str], tmp_lock: Path) -> list[SourceEntry]:
    _, all_entries = load_sources_lock(sources_lock)
    by_id = {e.id: e for e in all_entries}
    selected: list[SourceEntry] = []
    missing: list[str] = []
    for sid in input_ids:
        entry = by_id.get(sid)
        if entry is None:
            missing.append(sid)
        else:
            selected.append(entry)
    if missing:
        raise ValueError(f"Recipe references source/patch IDs missing from {sources_lock}: {missing}")

    lines = ["schema_version = 1", ""]
    for e in selected:
        urls_literal = ", ".join(json.dumps(u) for u in e.urls)
        lines.extend(
            [
                "[[sources]]",
                f"id = {json.dumps(e.id)}",
                f"name = {json.dumps(e.name)}",
                f"version = {json.dumps(e.version)}",
                f"filename = {json.dumps(e.filename)}",
                f"urls = [{urls_literal}]",
                f"license = {json.dumps(e.license)}",
                f"verification_status = {json.dumps(e.verification_status)}",
                f"sha256 = {json.dumps(e.sha256)}",
                f"signature_type = {json.dumps(e.signature_type)}",
                f"signature_url = {json.dumps(e.signature_url)}",
                f"notes = {json.dumps(e.notes)}",
                f"provenance_method = {json.dumps(e.provenance_method)}",
                f"provenance_reference = {json.dumps(e.provenance_reference)}",
                f"gpg_fingerprint = {json.dumps(e.gpg_fingerprint)}",
                f"provenance_verified_at = {json.dumps(e.provenance_verified_at)}",
                f"allow_expired_key = {'true' if e.allow_expired_key else 'false'}",
                "",
            ]
        )
    tmp_lock.parent.mkdir(parents=True, exist_ok=True)
    tmp_lock.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return selected


def fetch_package_sources(
    recipe_path: Path,
    sources_lock: Path,
    sources_dir: Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Separately fetch only upstream sources & patches declared by a package recipe."""
    recipe = load_package_recipe(recipe_path)
    subset_lock = sources_dir / f".{recipe.name}-subset.lock"
    _filter_sources_lock_for_ids(sources_lock, [*recipe.sources, *recipe.patches], subset_lock)
    try:
        report = fetch_sources(subset_lock, sources_dir, force=force)
        return report.to_dict()
    finally:
        subset_lock.unlink(missing_ok=True)


def collect_target_toolchain_fingerprint(rootfs: Path, build_deps: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Inspect target rootfs for declared build deps and deterministic toolchain fingerprint."""
    errors: list[str] = []
    deps_info: dict[str, Any] = {}
    for dep in build_deps:
        cand = rootfs / "usr" / "bin" / dep
        if not cand.exists():
            cand = rootfs / "usr" / "sbin" / dep
        if not cand.exists():
            errors.append(f"Missing declared build dependency in target rootfs '{rootfs}': {dep}")
        else:
            deps_info[dep] = {
                "path": f"/{cand.relative_to(rootfs).as_posix()}",
                "sha256": _sha256_file(cand.resolve()) if cand.resolve().is_file() else "symlink",
            }

    key_bins: dict[str, str] = {}
    for rel in ("usr/bin/gcc", "usr/bin/make", "usr/bin/bash", "usr/lib/libc.so.6"):
        p = rootfs / rel
        if p.is_file():
            key_bins[rel] = _sha256_file(p)
        elif p.is_symlink() and p.resolve().is_file():
            key_bins[rel] = _sha256_file(p.resolve())
        else:
            errors.append(f"Target rootfs missing core runtime/toolchain file: {p}")

    tool_versions: dict[str, str] = {}
    target_ld = rootfs / "usr" / "lib" / "ld-linux-x86-64.so.2"
    lib_path = f"{rootfs}/usr/lib"
    for tool_name, rel in (("gcc", "usr/bin/gcc"), ("make", "usr/bin/make"), ("bash", "usr/bin/bash")):
        tpath = rootfs / rel
        if target_ld.is_file() and tpath.is_file():
            proc = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_path, str(tpath), "--version"],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                tool_versions[tool_name] = proc.stdout.splitlines()[0].strip()

    inputs = hashlib.sha256()
    for prefix in ("usr/include", "usr/lib"):
        for path in sorted((rootfs / prefix).rglob("*")):
            if path.is_symlink() or path.is_file():
                value = os.readlink(path) if path.is_symlink() else _sha256_file(path)
                inputs.update(path.relative_to(rootfs).as_posix().encode() + b"\0" + value.encode() + b"\0")
    fp_payload = {"target_inputs": inputs.hexdigest(), "key_bins": key_bins, "tool_versions": tool_versions, "deps": deps_info}
    digest = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()
    return {"digest": digest, "key_binaries": key_bins, "tool_versions": tool_versions, "build_deps": deps_info}, errors


def compute_m2_cache_key(
    recipe: PackageRecipe,
    verified_inputs: list[dict[str, str]],
    toolchain_fingerprint: dict[str, Any],
    jobs: int,
) -> str:
    """Compute deterministic cache key covering sources, patches, recipe, params, toolchain, and deps."""
    del jobs  # Parallel job count does not alter logical build inputs, while params below do.
    payload = {
        "schema_version": recipe.schema_version,
        "name": recipe.name,
        "version": recipe.version,
        "release": recipe.release,
        "arch": recipe.arch,
        "recipe_sha256": recipe.recipe_sha256,
        "script_sha256": recipe.script_sha256,
        "inputs": sorted(verified_inputs, key=lambda x: x["id"]),
        "build_deps": recipe.build_deps,
        "runtime_deps": recipe.runtime_deps,
        "phases": recipe.phases,
        "check_required": recipe.check_required,
        "source_date_epoch": recipe.source_date_epoch,
        "ownership_rule": {
            "owner": recipe.default_owner,
            "group": recipe.default_group,
            "uid": recipe.default_uid,
            "gid": recipe.default_gid,
        },
        "toolchain_digest": toolchain_fingerprint["digest"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_m2_sandbox_command(
    *,
    rootfs: Path,
    inputs_dir: Path,
    build_dir: Path,
    staging_dir: Path,
    recipe_dir: Path,
    script_name: str,
    phase: str,
    jobs: int,
    source_date_epoch: int,
    cflags: str = DEFAULT_HARDENING_CFLAGS,
    cxxflags: str = DEFAULT_HARDENING_CXXFLAGS,
    ldflags: str = DEFAULT_HARDENING_LDFLAGS,
) -> list[str]:
    """Construct rootless offline (`--net`) read-only rootfs sandbox command."""
    return [
        "podman",
        "unshare",
        "unshare",
        "--mount",
        "--pid",
        "--net",
        "--fork",
        "bash",
        "-c",
        _M2_SANDBOX_SCRIPT,
        "furrbyte-m2-sandbox",
        str(rootfs.resolve()),
        str(inputs_dir.resolve()),
        str(build_dir.resolve()),
        str(staging_dir.resolve()),
        str(recipe_dir.resolve()),
        str(jobs),
        script_name,
        phase,
        str(source_date_epoch),
        cflags,
        cxxflags,
        ldflags,
    ]


def verify_staging_tree(staging_dir: Path, recipe: PackageRecipe, rootfs: Path) -> tuple[bool, list[str], dict[str, Any]]:
    """Verify non-empty staging, expected outputs, path safety, and target ELF isolation."""
    errors: list[str] = []
    details: dict[str, Any] = {"expected_checked": [], "elf_audits": {}}

    if not staging_dir.is_dir():
        return False, [f"Staging directory does not exist: {staging_dir}"], details

    file_count = 0
    for dirpath, dirs, filenames in os.walk(staging_dir, followlinks=False):
        for fname in [*filenames, *(d for d in dirs if (Path(dirpath) / d).is_symlink())]:
            full = Path(dirpath) / fname
            file_count += 1
            if full.is_symlink():
                target = os.readlink(full)
                # Relative targets escaping staging hierarchy or unsafe traversal are flagged
                if target.startswith("/"):
                    continue
                resolved_target = os.path.normpath(os.path.join(os.path.dirname(full.relative_to(staging_dir)), target))
                if resolved_target == ".." or resolved_target.startswith(".." + os.sep):
                    errors.append(f"Staging symlink escapes staging root: {full.relative_to(staging_dir)} -> {target}")

    if file_count == 0:
        errors.append(f"Staging directory is empty (no installed files produced): {staging_dir}")

    for rel in recipe.expected_files:
        cand = staging_dir / rel
        if not cand.exists() and not cand.is_symlink():
            errors.append(f"Missing expected file in staging: {rel}")
        else:
            details["expected_checked"].append(rel)

    readelf_bin = rootfs / "usr" / "bin" / "readelf"
    target_ld = rootfs / "usr" / "lib" / "ld-linux-x86-64.so.2"
    lib_dir = f"{staging_dir}/usr/lib:{rootfs}/usr/lib"
    for rel in recipe.elf_binaries:
        bin_path = staging_dir / rel
        if not bin_path.is_file():
            errors.append(f"Declared ELF binary missing in staging: {rel}")
            continue
        with open(bin_path, "rb") as fh:
            if fh.read(4) != b"\x7fELF":
                errors.append(f"Declared ELF binary is not ELF magic: {rel}")
                continue
        if readelf_bin.is_file() and target_ld.is_file():
            readelf_cmd = [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, str(readelf_bin)]
            hdr = subprocess.run([*readelf_cmd, "-h", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            itr = subprocess.run([*readelf_cmd, "-l", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            dyn = subprocess.run([*readelf_cmd, "-d", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            rres = analyze_readelf_output(hdr, itr, dyn, workspace_root=str(rootfs.parent))
            is_shared_lib = ".so" in Path(rel).name
            filtered_rres_errors = [
                e for e in rres["errors"] if not (is_shared_lib and "PT_INTERP is ''" in e)
            ]
            if filtered_rres_errors:
                errors.append(f"ELF metadata failed for {rel}: {'; '.join(filtered_rres_errors)}")
            lst = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, "--list", str(bin_path)],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            lres = analyze_loader_list_output(lst.stdout, lfs_root=str(rootfs), staging_lib=str(staging_dir / "usr/lib"))
            if lst.returncode != 0 or not lres["valid"]:
                errors.append(f"DSO isolation failed for {rel}: {'; '.join(lres['errors']) or f'rc={lst.returncode}'}")
            else:
                details["elf_audits"][rel] = {"dsos": lres["resolved"], "rpath": rres["rpath_entries"]}

    return len(errors) == 0, errors, details


def generate_staging_manifest(staging_dir: Path, recipe: PackageRecipe) -> dict[str, Any]:
    """Generate deterministic file manifest normalizing ownership independently of build user UID."""
    entries: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(staging_dir, followlinks=False):
        dirnames.sort()
        filenames.sort()
        rel_dir = Path(dirpath).relative_to(staging_dir)
        for dname in dirnames:
            full_d = Path(dirpath) / dname
            st = os.lstat(full_d)
            rel_path = (rel_dir / dname).as_posix()
            entries.append(
                {
                    "path": rel_path,
                    "type": "link" if stat.S_ISLNK(st.st_mode) else "dir",
                    "mode": f"0o{(st.st_mode & 0o7777):04o}",
                    "uid": recipe.default_uid,
                    "gid": recipe.default_gid,
                    "owner": recipe.default_owner,
                    "group": recipe.default_group,
                    "size": 0,
                    "target": os.readlink(full_d) if stat.S_ISLNK(st.st_mode) else None,
                    "sha256": None,
                }
            )
        for fname in filenames:
            full = Path(dirpath) / fname
            st = os.lstat(full)
            is_lnk = stat.S_ISLNK(st.st_mode)
            rel_path = (rel_dir / fname).as_posix()
            entries.append(
                {
                    "path": rel_path,
                    "type": "link" if is_lnk else "file",
                    "mode": f"0o{(st.st_mode & 0o7777):04o}",
                    "uid": recipe.default_uid,
                    "gid": recipe.default_gid,
                    "owner": recipe.default_owner,
                    "group": recipe.default_group,
                    "size": 0 if is_lnk else st.st_size,
                    "target": os.readlink(full) if is_lnk else None,
                    "sha256": None if is_lnk else compute_sha256(full),
                }
            )

    entries.sort(key=lambda e: e["path"])
    canonical_bytes = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest_sha256 = hashlib.sha256(canonical_bytes).hexdigest()
    return {
        "schema_version": 1,
        "package": f"{recipe.name}-{recipe.version}-{recipe.release}.{recipe.arch}",
        "ownership_policy": {
            "normalized": True,
            "independent_of_builder_uid": True,
            "default_owner": recipe.default_owner,
            "default_group": recipe.default_group,
            "default_uid": recipe.default_uid,
            "default_gid": recipe.default_gid,
        },
        "entry_count": len(entries),
        "manifest_sha256": manifest_sha256,
        "entries": entries,
    }


def _copy_staging_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        _host_unshare_rm_tree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, symlinks=True)


def compare_m2_manifests(manifest_a_path: Path, manifest_b_path: Path) -> dict[str, Any]:
    """Compare two M2 file manifests entry-by-entry and report exact reproducibility matches & diffs."""
    a = json.loads(manifest_a_path.read_text(encoding="utf-8"))
    b = json.loads(manifest_b_path.read_text(encoding="utf-8"))
    map_a = {e["path"]: e for e in a.get("entries", [])}
    map_b = {e["path"]: e for e in b.get("entries", [])}
    all_paths = sorted(set(map_a.keys()) | set(map_b.keys()))

    identical: list[str] = []
    sha256_diffs: list[dict[str, Any]] = []
    metadata_diffs: list[dict[str, Any]] = []
    only_a: list[str] = []
    only_b: list[str] = []

    for path in all_paths:
        ea = map_a.get(path)
        eb = map_b.get(path)
        if ea is None:
            only_b.append(path)
        elif eb is None:
            only_a.append(path)
        elif ea == eb:
            identical.append(path)
        elif ea.get("sha256") != eb.get("sha256"):
            sha256_diffs.append({"path": path, "sha256_a": ea.get("sha256"), "sha256_b": eb.get("sha256")})
        else:
            metadata_diffs.append({"path": path, "a": ea, "b": eb})

    reproducible = not only_a and not only_b and not sha256_diffs and not metadata_diffs
    return {
        "schema_version": 1,
        "reproducible_bit_for_bit": reproducible,
        "manifest_sha256_a": a.get("manifest_sha256"),
        "manifest_sha256_b": b.get("manifest_sha256"),
        "total_paths": len(all_paths),
        "identical_count": len(identical),
        "sha256_diff_count": len(sha256_diffs),
        "metadata_diff_count": len(metadata_diffs),
        "only_a": only_a,
        "only_b": only_b,
        "sha256_diffs": sha256_diffs,
        "metadata_diffs": metadata_diffs,
    }


def _validate_external_output_dir(output_dir: Path, repo_root: Path) -> str | None:
    res = validate_workspace(output_dir, repo_root, min_free_gib=0.0)
    if not res.valid:
        return "; ".join(res.errors)
    return None


def _build_path(base: Path, relative: str) -> Path:
    path = safe_resolve_under(base, relative)
    if path != base / relative:
        raise ValueError(f"Build path must not traverse symlinks: {relative}")
    return path


def build_package(
    recipe_path: Path,
    workspace: Path,
    sources_lock: Path,
    keyring_dir: Path,
    *,
    rootfs: Path | None = None,
    output_dir: Path | None = None,
    jobs: int = DEFAULT_M2_JOBS,
    no_cache: bool = False,
    build_id: str | None = None,
    repo_root: Path | None = None,
    dependency_manifests: dict[str, str] | None = None,
) -> M2BuildReport:
    """Execute full fail-closed M2 offline build, staging check, manifest, provenance, and cache."""
    effective_repo = (repo_root or _find_repo_root()).resolve()
    ws = workspace.resolve()
    ws_check = validate_workspace(ws, effective_repo)
    pkg_id = recipe_path.stem
    run_id = build_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", run_id) or run_id in {".", ".."}:
        raise ValueError("build_id must be a single safe path component")
    logs_dir = safe_resolve_under(ws, f"logs/m2/{run_id}")
    errors: list[str] = []

    if not ws_check.valid:
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(rootfs or (ws / "rootfs")),
            recipe_path=str(recipe_path),
            staging_dir="",
            output_dir="",
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=list(ws_check.errors),
        )

    try:
        recipe = load_package_recipe(recipe_path)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "error.log").write_text(f"Recipe validation failed: {exc}\n", encoding="utf-8")
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(rootfs or (ws / "rootfs")),
            recipe_path=str(recipe_path),
            staging_dir="",
            output_dir="",
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=[str(exc)],
        )

    pkg_id = f"{recipe.name}-{recipe.version}-{recipe.release}.{recipe.arch}"
    effective_rootfs = (rootfs or (ws / "work" / "rootfs-m2-base")).resolve()
    base_out = output_dir.resolve() if output_dir else _build_path(ws, "artifacts/m2/packages")
    out_err = _validate_external_output_dir(base_out, effective_repo)
    if out_err:
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir=str(base_out),
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=[out_err],
        )

    if not effective_rootfs.is_dir():
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir=str(base_out),
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=[f"Target rootfs directory missing: {effective_rootfs}"],
        )

    logs_dir = _build_path(ws, f"logs/m2/{pkg_id}/{run_id}")
    logs_dir.mkdir(parents=True, exist_ok=True)
    pub_dir = _build_path(base_out, f"{pkg_id}/{run_id}")

    # Step 1: Fail-closed source & patch verification (subset lock matching declared inputs)
    tmp_run_dir = _build_path(ws, f"build/m2/{pkg_id}/{run_id}")
    tmp_run_dir.mkdir(parents=True, exist_ok=True)
    subset_lock = tmp_run_dir / "inputs.lock"
    try:
        input_entries = _filter_sources_lock_for_ids(sources_lock, [*recipe.sources, *recipe.patches], subset_lock)
    except ValueError as exc:
        errors.append(str(exc))
        (logs_dir / "error.log").write_text("\n".join(errors) + "\n", encoding="utf-8")
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir=str(pub_dir),
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=errors,
        )

    ver_report = verify_sources(
        subset_lock,
        ws / "sources",
        verify_signatures=True,
        keyring_dir=keyring_dir,
    )
    if not ver_report.passed:
        errors.extend([f"{r.id}: {r.reason}" for r in ver_report.results if r.status != CheckStatus.PASS])
        if not errors:
            errors.extend(ver_report.manifest_errors)
        (logs_dir / "error.log").write_text("\n".join(errors) + "\n", encoding="utf-8")
        _host_unshare_rm_tree(tmp_run_dir)
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir=str(pub_dir),
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=errors,
        )

    verified_inputs = [
        {"id": e.id, "version": e.version, "filename": e.filename, "sha256": e.sha256, "provenance_method": e.provenance_method}
        for e in input_entries
    ]

    # Step 2: Verify target build deps and compute toolchain fingerprint
    staged = dependency_manifests or {}
    tool_deps = [dep for dep in recipe.build_deps if re.split(r"[\s<>=!]", dep, maxsplit=1)[0] not in staged]
    tc_fp, dep_errors = collect_target_toolchain_fingerprint(effective_rootfs, tool_deps)
    if staged:
        tc_fp["dependency_manifests"] = staged
        tc_fp["digest"] = hashlib.sha256(json.dumps(tc_fp, sort_keys=True).encode()).hexdigest()
    if dep_errors:
        errors.extend(dep_errors)
        (logs_dir / "error.log").write_text("\n".join(errors) + "\n", encoding="utf-8")
        _host_unshare_rm_tree(tmp_run_dir)
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key="",
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir=str(pub_dir),
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            errors=errors,
        )

    cache_key = compute_m2_cache_key(recipe, verified_inputs, tc_fp, jobs)
    cache_dir = _build_path(ws, f"cache/m2/{pkg_id}/{cache_key}")
    cache_staging = cache_dir / "staging"
    cache_manifest_path = cache_dir / "file-manifest.json"
    cache_ok_stamp = cache_dir / "CACHE_COMPLETE"

    phases_done: list[StepPhaseResult] = []
    cache_hit = False
    staging_work = tmp_run_dir / "staging"
    build_work = tmp_run_dir / "work"
    inputs_work = tmp_run_dir / "inputs"

    if not no_cache and cache_ok_stamp.is_file() and cache_staging.is_dir() and cache_manifest_path.is_file():
        cache_hit = True
        _copy_staging_tree(cache_staging, staging_work)
    else:
        build_work.mkdir(parents=True, exist_ok=True)
        staging_work.mkdir(parents=True, exist_ok=True)
        inputs_work.mkdir(parents=True, exist_ok=True)
        # Expose ONLY verified files declared in the recipe to the sandbox via ro bind mount
        for e in input_entries:
            copied = inputs_work / e.filename
            shutil.copy2(ws / "sources" / e.filename, copied)
            if compute_sha256(copied) != e.sha256:
                raise ValueError(f"source changed while staging: {e.filename}")

        for phase in recipe.phases:
            if phase == "check" and not recipe.check_required:
                phases_done.append(StepPhaseResult(phase, CheckStatus.SKIP, 0, 0.0, ""))
                continue
            cmd = build_m2_sandbox_command(
                rootfs=effective_rootfs,
                inputs_dir=inputs_work,
                build_dir=build_work,
                staging_dir=staging_work,
                recipe_dir=Path(recipe.recipe_path).parent,
                script_name=recipe.script,
                phase=phase,
                jobs=jobs,
                source_date_epoch=recipe.source_date_epoch,
            )
            t0 = time.monotonic()
            proc = _run_recipe(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
            dt = round(time.monotonic() - t0, 3)
            plog = logs_dir / f"{phase}.log"
            plog.write_text(
                proc.stdout + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else ""),
                encoding="utf-8",
                newline="\n",
            )
            if proc.returncode != 0:
                phases_done.append(StepPhaseResult(phase, CheckStatus.FAIL, proc.returncode, dt, str(plog)))
                errors.append(f"Phase '{phase}' failed with exit code {proc.returncode} (see {plog})")
                break
            phases_done.append(StepPhaseResult(phase, CheckStatus.PASS, 0, dt, str(plog)))

    staging_meta: dict[str, Any] = {}
    if not errors:
        ok_stage, stg_errors, staging_meta = verify_staging_tree(staging_work, recipe, effective_rootfs)
        if not ok_stage:
            errors.extend(stg_errors)

    if errors:
        (logs_dir / "error.log").write_text("\n".join(errors) + "\n", encoding="utf-8")
        # Never publish incomplete/failed outputs into package artifacts or cache
        _host_unshare_rm_tree(tmp_run_dir)
        return M2BuildReport(
            passed=False,
            package_id=pkg_id,
            run_id=run_id,
            cache_key=cache_key,
            cache_hit=False,
            workspace=str(ws),
            rootfs=str(effective_rootfs),
            recipe_path=recipe.recipe_path,
            staging_dir="",
            output_dir="",
            manifest_path="",
            report_path="",
            log_dir=str(logs_dir),
            manifest_sha256="",
            phases=phases_done,
            errors=errors,
        )

    manifest_payload = generate_staging_manifest(staging_work, recipe)

    # Atomic staging publication (temp dir -> rename) into output dir
    pub_tmp = _build_path(base_out, f"{pkg_id}/.{run_id}.tmp")
    _copy_staging_tree(staging_work, pub_tmp / "staging")
    manifest_file_tmp = pub_tmp / "file-manifest.json"
    manifest_file_tmp.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8", newline="\n")

    provenance = {
        "schema_version": 1,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": {"os": platform.system(), "arch": platform.machine(), "kernel": platform.release()},
        "recipe": recipe.to_dict(),
        "inputs": verified_inputs,
        "toolchain_fingerprint": tc_fp,
        "sandbox_isolation": {
            "offline_net_ns": True,
            "read_only_rootfs": True,
            "read_only_sources": True,
            "writable_paths": ["/build", "/staging", "/tmp", "/dev", "/run"],
        },
        "build_params": {
            "jobs": jobs,
            "source_date_epoch": recipe.source_date_epoch,
            "no_cache": no_cache,
            "cache_key": cache_key,
            "cache_hit": cache_hit,
        },
        "staging_verification": staging_meta,
    }

    pub_staging = pub_dir / "staging"
    pub_manifest = pub_dir / "file-manifest.json"
    pub_report = pub_dir / "build-report.json"

    report_obj = M2BuildReport(
        passed=True,
        package_id=pkg_id,
        run_id=run_id,
        cache_key=cache_key,
        cache_hit=cache_hit,
        workspace=str(ws),
        rootfs=str(effective_rootfs),
        recipe_path=recipe.recipe_path,
        staging_dir=str(pub_staging),
        output_dir=str(pub_dir),
        manifest_path=str(pub_manifest),
        report_path=str(pub_report),
        log_dir=str(logs_dir),
        manifest_sha256=manifest_payload["manifest_sha256"],
        phases=phases_done,
        errors=[],
        provenance=provenance,
    )
    (pub_tmp / "build-report.json").write_text(json.dumps(report_obj.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n")
    if pub_dir.exists():
        _host_unshare_rm_tree(pub_dir)
    pub_dir.parent.mkdir(parents=True, exist_ok=True)
    pub_tmp.rename(pub_dir)

    if not cache_hit and not cache_ok_stamp.is_file():
        # A standalone build and a batch can finish the same package at once.
        import fcntl

        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        with (cache_dir.parent / ".publish.lock").open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            if not cache_ok_stamp.is_file():
                cache_tmp = _build_path(ws, f"cache/m2/{pkg_id}/.{cache_key}.tmp")
                _copy_staging_tree(pub_staging, cache_tmp / "staging")
                shutil.copyfile(pub_manifest, cache_tmp / "file-manifest.json")
                shutil.copyfile(pub_report, cache_tmp / "build-report.json")
                (cache_tmp / "CACHE_COMPLETE").write_text(cache_key + "\n", encoding="utf-8", newline="\n")
                if cache_dir.exists():
                    _host_unshare_rm_tree(cache_dir)
                cache_tmp.rename(cache_dir)

    _host_unshare_rm_tree(tmp_run_dir)
    return report_obj


def _toml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _toml_str_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_quote(item) for item in items) + "]"


def render_furinfo_toml(
    recipe: PackageRecipe,
    *,
    include_runtime_deps: bool = True,
    conflicts: list[str] | None = None,
    provides: list[str] | None = None,
    replaces: list[str] | None = None,
    config_files: list[str] | None = None,
    triggers: list[str] | None = None,
) -> str:
    """Render `.FURINFO.toml` metadata from a declarative M2 `PackageRecipe` for `furpkg pack`."""
    arch = "any" if recipe.arch == "noarch" else recipe.arch
    deps = list(recipe.runtime_deps) if include_runtime_deps else []
    source_id = recipe.sources[0] if recipe.sources else recipe.name
    lines = [
        "schema_version = 1",
        f"name = {_toml_quote(recipe.name)}",
        f"version = {_toml_quote(recipe.version)}",
        f"release = {recipe.release}",
        f"architecture = {_toml_quote(arch)}",
        f"description = {_toml_quote(recipe.description)}",
        f"license = {_toml_quote(recipe.license)}",
        f"upstream_url = {_toml_quote(recipe.homepage)}",
        f"build_source_id = {_toml_quote(source_id)}",
        f"build_epoch = {recipe.source_date_epoch}",
        f"dependencies = {_toml_str_list(deps)}",
        f"conflicts = {_toml_str_list(conflicts or [])}",
        f"provides = {_toml_str_list(provides or [])}",
        f"replaces = {_toml_str_list(replaces or [])}",
        f"config_files = {_toml_str_list(config_files or [])}",
        f"triggers = {_toml_str_list(triggers or [])}",
    ]
    return "\n".join(lines) + "\n"


def pack_m2_staging_to_fur(
    recipe_path: Path,
    staging_dir: Path,
    output_fur: Path,
    *,
    furpkg_bin: Path,
    sign_key: Path | None = None,
    include_runtime_deps: bool = True,
) -> dict[str, Any]:
    """Delegate `.fur` archive creation from M2 staging strictly to Rust `furpkg pack`."""
    recipe = load_package_recipe(recipe_path)
    staging = staging_dir.resolve()
    if not staging.is_dir():
        raise FileNotFoundError(f"M2 staging directory not found: {staging}")
    if not furpkg_bin.is_file():
        raise FileNotFoundError(f"furpkg binary not found: {furpkg_bin}")

    out_path = output_fur.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = out_path.with_suffix(".furinfo.toml")
    meta_path.write_text(
        render_furinfo_toml(recipe, include_runtime_deps=include_runtime_deps),
        encoding="utf-8",
        newline="\n",
    )

    cmd = [
        str(furpkg_bin),
        "pack",
        "--staging",
        str(staging),
        "--metadata",
        str(meta_path),
        "--output",
        str(out_path),
        "--json",
    ]
    if sign_key is not None:
        cmd.extend(["--sign-key", str(sign_key.resolve())])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"furpkg pack failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    payload = json.loads(proc.stdout)
    payload["metadata_toml"] = str(meta_path)
    return payload


def resolve_package_dag(
    packages_dir: Path,
    targets: list[str] | None = None,
    *,
    known_provided: set[str] | None = None,
) -> dict[str, Any]:
    """Discover M2 recipes under `packages_dir`, validate build+runtime DAG, and return build order.

    Explains missing dependencies (outside `known_provided`) and detects dependency cycles cleanly.
    """
    recipes_by_name: dict[str, PackageRecipe] = {}
    errors: list[str] = []
    for rpath in sorted(packages_dir.rglob("recipe.toml")):
        rec = load_package_recipe(rpath)
        if rec.name in recipes_by_name:
            errors.append(f"Duplicate recipe name '{rec.name}' at {rpath}")
        else:
            recipes_by_name[rec.name] = rec

    provided = set(known_provided or set())
    target_set = list(targets) if targets else sorted(recipes_by_name.keys())
    for t in target_set:
        if t not in recipes_by_name:
            errors.append(f"Requested package '{t}' not found under {packages_dir}")

    if errors:
        return {"valid": False, "build_order": [], "errors": errors, "recipes": sorted(recipes_by_name.keys())}

    # Expand transitive closure from requested targets
    needed: set[str] = set()
    dependencies: dict[str, set[str]] = {}
    stack = list(target_set)
    missing_deps: list[str] = []
    while stack:
        name = stack.pop()
        if name in needed:
            continue
        needed.add(name)
        dependencies[name] = set()
        rec = recipes_by_name[name]
        for dep in list(rec.build_deps) + list(rec.runtime_deps):
            dep_name = re.split(r"[\s<>=!]", dep.strip(), maxsplit=1)[0]
            if not dep_name:
                continue
            if dep_name in recipes_by_name:
                dependencies[name].add(dep_name)
                if dep_name not in needed:
                    stack.append(dep_name)
            elif dep_name not in provided:
                missing_deps.append(f"Package '{name}' requires missing dependency '{dep_name}'")

    if missing_deps:
        return {
            "valid": False,
            "build_order": [],
            "errors": sorted(set(missing_deps)),
            "recipes": sorted(recipes_by_name.keys()),
        }

    # Kahn topological sort with lexicographical tie-break
    in_degree = {name: len(parents) for name, parents in dependencies.items()}
    dependents: dict[str, list[str]] = {n: [] for n in needed}
    for name in sorted(needed):
        for parent in dependencies[name]:
            dependents[parent].append(name)

    ready = sorted(n for n, deg in in_degree.items() if deg == 0)
    order: list[str] = []
    while ready:
        cur = ready.pop(0)
        order.append(cur)
        for child in sorted(dependents[cur]):
            in_degree[child] -= 1
            if in_degree[child] == 0:
                ready.append(child)
                ready.sort()

    if len(order) != len(needed):
        cyclic = sorted(n for n, deg in in_degree.items() if deg > 0)
        return {
            "valid": False,
            "build_order": [],
            "errors": [f"Circular dependency cycle detected among packages: {', '.join(cyclic)}"],
            "recipes": sorted(recipes_by_name.keys()),
        }

    return {
        "valid": True,
        "build_order": order,
        "dependencies": {name: sorted(dependencies[name]) for name in order},
        "recipe_paths": {name: recipes_by_name[name].recipe_path for name in order},
        "errors": [],
        "recipes": sorted(recipes_by_name.keys()),
    }

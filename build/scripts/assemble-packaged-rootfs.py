#!/usr/bin/env python3
"""M3.3 Packaged Base System Assembler: packs audited Stage 3/4 + M2 components into signed .fur
archives and assembles a brand-new bootable Furrbyte rootfs + UEFI GPT image via `furpkg install`."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from package_versions import latest_archives
except ImportError:  # pragma: no cover - fallback when imported by path in tests
    from build.scripts.package_versions import latest_archives  # type: ignore[no-redef]

GENERATED_CACHES = {
    "etc/ld.so.cache",
    "var/cache/ldconfig/aux-cache",
    "usr/share/info/dir",
}

# Mutable host/account state that MUST NEVER be shipped inside any .fur package payload
# (Issue #12 / GHSA-p39r-xc96-p6j4).
FORBIDDEN_PAYLOAD_EXACT = frozenset({
    "etc/machine-id",
    "etc/passwd",
    "etc/passwd-",
    "etc/shadow",
    "etc/shadow-",
    "etc/group",
    "etc/group-",
    "etc/gshadow",
    "etc/gshadow-",
})

_SYSTEMD_WANTS_RE = re.compile(r"^etc/systemd/system/[^/]+\.wants(?:/.*)?$")

# Accurate SPDX license identifiers for Stage 3 / Furrbyte base packages (Issue #15).
PACKAGE_SPDX_LICENSES: dict[str, str] = {
    "acl": "LGPL-2.1-or-later AND GPL-2.0-or-later",
    "attr": "LGPL-2.1-or-later AND GPL-2.0-or-later",
    "autoconf": "GPL-3.0-or-later",
    "automake": "GPL-2.0-or-later",
    "bash": "GPL-3.0-or-later",
    "bc": "BSD-2-Clause",
    "binutils": "GPL-3.0-or-later",
    "bison": "GPL-3.0-or-later",
    "bzip2": "bzip2-1.0.6",
    "coreutils": "GPL-3.0-or-later",
    "curl": "curl",
    "dbus": "AFL-2.1 OR GPL-2.0-or-later",
    "diffutils": "GPL-3.0-or-later",
    "e2fsprogs": "GPL-2.0-only AND LGPL-2.0-only",
    "elfutils": "GPL-2.0-or-later OR LGPL-3.0-or-later",
    "expat": "MIT",
    "file": "BSD-2-Clause",
    "findutils": "GPL-3.0-or-later",
    "flex": "BSD-2-Clause",
    "flit-core": "BSD-3-Clause",
    "gawk": "GPL-3.0-or-later",
    "gcc": "GPL-3.0-or-later WITH GCC-exception-3.1",
    "gdbm": "GPL-3.0-or-later",
    "gettext": "GPL-3.0-or-later AND LGPL-2.1-or-later",
    "glibc": "LGPL-2.1-or-later",
    "gmp": "LGPL-3.0-or-later OR GPL-2.0-or-later",
    "gperf": "GPL-3.0-or-later",
    "grep": "GPL-3.0-or-later",
    "grub-efi": "GPL-3.0-or-later",
    "gzip": "GPL-3.0-or-later",
    "iana-etc": "MIT",
    "iproute2": "GPL-2.0-only",
    "jinja2": "BSD-3-Clause",
    "kbd": "GPL-2.0-or-later",
    "kmod": "LGPL-2.1-or-later AND GPL-2.0-or-later",
    "libcap": "BSD-3-Clause OR GPL-2.0-only",
    "libffi": "MIT",
    "libtool": "GPL-2.0-or-later",
    "libxcrypt": "LGPL-2.1-or-later",
    "lz4": "BSD-2-Clause AND GPL-2.0-or-later",
    "m4": "GPL-3.0-or-later",
    "make": "GPL-3.0-or-later",
    "markupsafe": "BSD-3-Clause",
    "meson": "Apache-2.0",
    "mpc": "LGPL-3.0-or-later",
    "mpfr": "LGPL-3.0-or-later",
    "ncurses": "MIT",
    "ninja": "Apache-2.0",
    "openssl": "Apache-2.0",
    "packaging": "Apache-2.0 OR BSD-2-Clause",
    "patch": "GPL-3.0-or-later",
    "perl": "Artistic-1.0-Perl OR GPL-1.0-or-later",
    "pkgconf": "ISC",
    "procps-ng": "GPL-2.0-or-later AND LGPL-2.1-or-later",
    "psmisc": "GPL-2.0-or-later",
    "python": "PSF-2.0",
    "readline": "GPL-3.0-or-later",
    "sed": "GPL-3.0-or-later",
    "setuptools": "MIT",
    "shadow": "BSD-3-Clause",
    "systemd": "LGPL-2.1-or-later",
    "tar": "GPL-3.0-or-later",
    "texinfo": "GPL-3.0-or-later",
    "tzdata": "LicenseRef-Public-Domain",
    "util-linux": "GPL-2.0-or-later AND LGPL-2.1-or-later",
    "wheel": "MIT",
    "xz": "0BSD",
    "zlib": "Zlib",
    "zstd": "BSD-3-Clause",
    "furrbyte-base-layout": "Apache-2.0",
    "furrbyte-furpkg": "Apache-2.0",
    "furrbyte-linux-kernel": "GPL-2.0-only",
    "furrbyte-system-config": "Apache-2.0",
    "furrbyte-seed-python": "PSF-2.0",
    "furrbyte-seed-perl": "Artistic-1.0-Perl OR GPL-1.0-or-later",
    "furrbyte-seed-toolchain": "GPL-3.0-or-later WITH GCC-exception-3.1",
}

EXCLUDED_PREFIXES = (
    "dev/",
    "proc/",
    "sys/",
    "run/",
    "tmp/",
    "sources/",
    "build/",
    "recipes/",
    "tools/",
    "test-sources/",
    "rust-sources/",
    "var/lib/furpkg/",
    "home/tester/",
)
EXCLUDED_EXACT = {
    "dev", "proc", "sys", "run", "tmp", "sources", "build", "recipes", "tools",
    "test-sources", "rust-sources", "var/lib/furpkg", "home/tester",
    # Do not ship M1 serial grub.cfg with hardcoded PARTUUID or default.target override (Issue #12).
    "boot/grub/grub.cfg",
    "etc/systemd/system/default.target",
}

def _run_rootless(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    if os.geteuid() == 0:
        return subprocess.run(cmd, **kwargs)
    return subprocess.run(["podman", "unshare", *cmd], **kwargs)

PRIVILEGED_PACKAGES = {"dbus", "shadow", "util-linux"}
M2_OVERRIDE_PACKAGES = {"zlib", "bzip2", "xz", "gzip"}
BUILD_EPOCH = 1744156800

FURRBYTE_ESP_PARTUUID = "f0000001-0001-4000-a000-000000000001"
FURRBYTE_ROOT_PARTUUID = "f0000001-0001-4000-a000-000000000002"
FURRBYTE_DISK_GUID = "f0000001-0001-4000-a000-000000000000"


def canonicalize_rel(raw: str) -> str:
    rel = raw.lstrip("/").rstrip("/")
    for old, new in (("bin/", "usr/bin/"), ("lib/", "usr/lib/"), ("sbin/", "usr/sbin/")):
        if rel.startswith(old):
            return new + rel[len(old):]
    return rel


def is_forbidden_payload_path(rel: str) -> bool:
    """Return True if `rel` is forbidden host/account state (etc/machine-id, etc/shadow*, etc/passwd*, etc/group*, etc/gshadow*)."""
    norm = rel.replace("\\", "/").lstrip("/").rstrip("/")
    if norm in FORBIDDEN_PAYLOAD_EXACT:
        return True
    parts = norm.split("/")
    if len(parts) == 2 and parts[0] == "etc":
        base = parts[1]
        if base.startswith(("shadow", "gshadow", "passwd", "group")):
            return True
    return False


def assert_no_forbidden_payload_paths(staging: Path, pkg_name: str) -> None:
    """Fail-closed check run immediately before packing every `.fur` archive."""
    violations: list[str] = []
    for dp, dns, fns in os.walk(staging, followlinks=False):
        rel_dp = Path(dp).relative_to(staging).as_posix()
        if rel_dp == ".":
            rel_dp = ""
        for entry in (*dns, *fns):
            rel = f"{rel_dp}/{entry}" if rel_dp else entry
            if is_forbidden_payload_path(rel):
                violations.append(rel)
    if violations:
        raise RuntimeError(
            f"Refusing to pack '{pkg_name}': forbidden mutable/account state in staging payload: {sorted(violations)}"
        )


def collect_etc_config_files(
    staging: Path,
    extra_config_files: list[str] | None = None,
    exempt_config_files: set[str] | None = None,
) -> list[str]:
    """Automatically mark every non-directory path under `etc/` as a config file unless explicitly exempted."""
    exempt = exempt_config_files or set()
    configs: set[str] = set()
    etc_root = staging / "etc"
    if etc_root.is_dir() and not etc_root.is_symlink():
        for dp, dns, fns in os.walk(etc_root, followlinks=False):
            rel_dp = Path(dp).relative_to(staging).as_posix()
            for d in list(dns):
                full_d = Path(dp) / d
                if full_d.is_symlink():
                    rel = f"{rel_dp}/{d}"
                    if rel not in exempt:
                        configs.add(rel)
                    dns.remove(d)
            for fn in fns:
                rel = f"{rel_dp}/{fn}"
                if rel not in exempt:
                    configs.add(rel)
    for extra in extra_config_files or []:
        norm = extra.replace("\\", "/").lstrip("/").rstrip("/")
        if norm in exempt:
            continue
        cand = staging / norm
        if (cand.is_file() or cand.is_symlink()) and not (cand.is_dir() and not cand.is_symlink()):
            configs.add(norm)
    return sorted(configs)


def resolve_package_license(
    pkg_name: str,
    *,
    source_licenses: dict[str, str] | None = None,
    source_ids: list[str] | None = None,
    existing_license: str | None = None,
) -> str:
    """Resolve an accurate SPDX license expression instead of defaulting to GPL-3.0-or-later."""
    if pkg_name in PACKAGE_SPDX_LICENSES:
        return PACKAGE_SPDX_LICENSES[pkg_name]
    if existing_license and existing_license.strip() not in ("", "Upstream", "NOASSERTION"):
        return existing_license.strip()
    if source_licenses:
        for sid in source_ids or []:
            lic = source_licenses.get(sid, "").strip()
            if lic and lic not in ("Upstream", "NOASSERTION"):
                return lic
        lic = source_licenses.get(pkg_name, "").strip()
        if lic and lic not in ("Upstream", "NOASSERTION"):
            return lic
    return "NOASSERTION"


def is_excluded(rel: str) -> bool:
    if not rel or rel in GENERATED_CACHES or rel in EXCLUDED_EXACT:
        return True
    if is_forbidden_payload_path(rel):
        return True
    if _SYSTEMD_WANTS_RE.match(rel):
        return True
    return any(rel.startswith(p) for p in EXCLUDED_PREFIXES)


def copy_entry(src: Path, dst: Path) -> None:
    st = os.lstat(src)
    mode = stat.S_IMODE(st.st_mode)
    if stat.S_ISLNK(st.st_mode):
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        os.symlink(os.readlink(src), dst)
    elif stat.S_ISDIR(st.st_mode):
        dst.mkdir(parents=True, exist_ok=True)
        os.chmod(dst, mode)
    elif stat.S_ISREG(st.st_mode):
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        shutil.copy2(src, dst)
        os.chmod(dst, mode)


def toml_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def write_furinfo(
    path: Path,
    *,
    name: str,
    version: str,
    description: str,
    license_id: str = "NOASSERTION",
    upstream_url: str = "https://github.com/Furrbyte/FurrbyteOS",
    source_id: str = "",
    dependencies: list[str] | None = None,
    config_files: list[str] | None = None,
) -> None:
    deps = "[" + ", ".join(toml_quote(d) for d in (dependencies or [])) + "]"
    cfgs = "[" + ", ".join(toml_quote(c) for c in (config_files or [])) + "]"
    lines = [
        "schema_version = 1",
        f"name = {toml_quote(name)}",
        f"version = {toml_quote(version)}",
        "release = 1",
        'architecture = "x86_64"',
        f"description = {toml_quote(description)}",
        f"license = {toml_quote(license_id)}",
        f"upstream_url = {toml_quote(upstream_url)}",
        f"build_source_id = {toml_quote(source_id or name)}",
        f"build_epoch = {BUILD_EPOCH}",
        f"dependencies = {deps}",
        "conflicts = []",
        "provides = []",
        "replaces = []",
        f"config_files = {cfgs}",
        "triggers = []",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def run_furpkg(furpkg_cmd: list[str], args: list[str]) -> str:
    proc = subprocess.run([*furpkg_cmd, *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"furpkg {' '.join(args[:4])} failed (rc={proc.returncode}):\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
        )
    return proc.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--repo-root", type=Path, required=True)
    args = ap.parse_args()

    ws = args.workspace.resolve()
    repo = args.repo_root.resolve()
    baseline_rootfs = ws / "rootfs"
    rust_rootfs = ws / "work" / "rootfs-m2-rust"
    furpkg_bin = ws / "artifacts" / "m3" / "furpkg"
    furrepo_bin = ws / "artifacts" / "m4" / "furrepo"
    dev_key = ws / "keys" / "dev-pkg.key"
    dev_pub = ws / "keys" / "dev-pkg.pub"
    tuf_root_pub = ws / "artifacts" / "m4" / "dev-repo" / "metadata" / "1.root.json"
    m2_fur_dir = ws / "artifacts" / "m3.3" / "m2-packages"

    furpkg_cmd = [
        str(rust_rootfs / "usr/lib/ld-linux-x86-64.so.2"),
        "--inhibit-cache",
        "--library-path",
        str(rust_rootfs / "usr/lib"),
        str(furpkg_bin),
    ]

    out_dir = ws / "artifacts" / "m3.3"
    pkg_dir = out_dir / "base-furs"
    work_stage = ws / "build" / "m3.3-staging"
    new_rootfs = ws / "work" / "rootfs-m33-packaged"
    img_stage = ws / "build" / "m3.3-image"

    for d in (pkg_dir, work_stage, new_rootfs, img_stage):
        if d.exists():
            _run_rootless(["rm", "-rf", str(d)], check=True)
        d.mkdir(parents=True, exist_ok=True)

    # Load M1 source versions, SPDX licenses & build plan order
    sources_raw = tomllib.loads((repo / "bootstrap/manifests/sources.lock").read_text(encoding="utf-8"))
    ver_by_src = {
        s["id"]: str(s.get("version", "1.0")).replace(" ", "_")
        for s in sources_raw.get("sources", [])
    }
    lic_by_src = {
        s["id"]: str(s.get("license", "")).strip()
        for s in sources_raw.get("sources", [])
    }
    plan_raw = tomllib.loads((repo / "build/manifests/m1-build-plan.toml").read_text(encoding="utf-8"))
    stage3_steps: list[dict[str, Any]] = [
        st for st in plan_raw.get("steps", []) if st.get("stage") == "base-system"
    ]

    # Collect exact ownership from manifests/stage3/files/*.files.json and stage4 manifests
    # Rule: last writer among Stage 3/4 manifests owns a regular file/symlink (none overlap except 3 caches!),
    # and M2-built packages own their declared paths exclusively.
    owner_of_non_dir: dict[str, str] = {}
    stage3_paths_by_pkg: dict[str, set[str]] = {}

    for step in stage3_steps:
        sid = step["id"]
        mf = ws / "manifests/stage3/files" / f"{sid}.files.json"
        if not mf.is_file():
            raise FileNotFoundError(f"Missing Stage 3 file manifest: {mf}")
        data = json.loads(mf.read_text(encoding="utf-8"))
        pset: set[str] = set()
        for key in ("added", "modified"):
            for item in data.get(key, []):
                rel = canonicalize_rel(item["path"])
                if is_excluded(rel) or rel in ("bin", "lib", "sbin", "lib64", "lib64/ld-linux-x86-64.so.2", "lib64/ld-lsb-x86-64.so.3"):
                    continue
                if item.get("type") != "dir":
                    owner_of_non_dir[rel] = sid
                pset.add(rel)
        stage3_paths_by_pkg[sid] = pset

    stage4_paths: dict[str, set[str]] = {}
    for s4_name, pkg_name in (("linux-kernel", "furrbyte-linux-kernel"), ("rootfs-config", "furrbyte-system-config")):
        mf = ws / "manifests/stage4/files" / f"{s4_name}.files.json"
        data = json.loads(mf.read_text(encoding="utf-8"))
        pset = set()
        for key in ("added", "modified"):
            for item in data.get(key, []):
                rel = canonicalize_rel(item["path"])
                if is_excluded(rel) or rel in ("bin", "lib", "sbin", "lib64"):
                    continue
                if item.get("type") != "dir":
                    owner_of_non_dir[rel] = pkg_name
                pset.add(rel)
        stage4_paths[pkg_name] = pset

    # Inspect M2 override `.fur` archives so their paths are owned exclusively by the M2 packages
    m2_furs: dict[str, Path] = {}
    available_m2 = latest_archives(sorted(m2_fur_dir.glob("*.fur")))
    for m2_pkg in sorted(M2_OVERRIDE_PACKAGES):
        if m2_pkg not in available_m2:
            raise FileNotFoundError(f"Missing M2 .fur for {m2_pkg} in {m2_fur_dir}")
        fur_p = available_m2[m2_pkg]
        m2_furs[m2_pkg] = fur_p
        insp = json.loads(run_furpkg(furpkg_cmd, ["inspect", str(fur_p), "--pubkey", str(dev_pub), "--json"]))
        for fe in insp["files"]:
            if fe["entry_type"] != "dir":
                owner_of_non_dir[fe["path"]] = m2_pkg

    # Audit every non-directory entry in baseline_rootfs to find any Stage 2 residuals not claimed by Stage 3/4
    residuals: list[str] = []
    for dp, dns, fns in os.walk(baseline_rootfs, followlinks=False):
        rel_dp = Path(dp).relative_to(baseline_rootfs).as_posix()
        if rel_dp == ".":
            rel_dp = ""
        # Prune excluded top-level dirs
        dns[:] = [d for d in sorted(dns) if not is_excluded((f"{rel_dp}/{d}" if rel_dp else d))]
        for d in list(dns):
            full_d = Path(dp) / d
            rel_d = f"{rel_dp}/{d}" if rel_dp else d
            if os.path.islink(full_d):
                # Top-level UsrMerge symlinks go into furrbyte-base-layout
                if rel_d not in ("bin", "lib", "sbin"):
                    c_rel = canonicalize_rel(rel_d)
                    if not is_excluded(c_rel) and c_rel not in owner_of_non_dir:
                        owner_of_non_dir[c_rel] = "furrbyte-bootstrap-seed"
                        residuals.append(c_rel)
                dns.remove(d)
        for fn in sorted(fns):
            rel_f = f"{rel_dp}/{fn}" if rel_dp else fn
            c_rel = canonicalize_rel(rel_f)
            if is_excluded(c_rel) or c_rel in ("lib64/ld-linux-x86-64.so.2", "lib64/ld-lsb-x86-64.so.3"):
                continue
            if c_rel not in owner_of_non_dir:
                owner_of_non_dir[c_rel] = "furrbyte-bootstrap-seed"
                residuals.append(c_rel)

    print(f"[M3.3] Audited baseline non-dir files: {len(owner_of_non_dir)} (bootstrap-seed={len(residuals)})")

    # Group all non-directory files strictly by their single authoritative owner
    files_by_owner: dict[str, list[str]] = {}
    for rel, owner in sorted(owner_of_non_dir.items()):
        files_by_owner.setdefault(owner, []).append(rel)

    packed_furs: list[dict[str, Any]] = []

    def pack_one(
        name: str,
        version: str,
        desc: str,
        staging: Path,
        *,
        allow_priv: bool = False,
        config_files: list[str] | None = None,
        exempt_config_files: set[str] | None = None,
        license_id: str | None = None,
        source_ids: list[str] | None = None,
    ) -> Path:
        # Fail closed if any forbidden host/account state leaked into staging (Issue #12 / GHSA-p39r-xc96-p6j4)
        assert_no_forbidden_payload_paths(staging, name)
        resolved_configs = collect_etc_config_files(
            staging,
            extra_config_files=config_files,
            exempt_config_files=exempt_config_files,
        )
        resolved_license = resolve_package_license(
            name,
            source_licenses=lic_by_src,
            source_ids=source_ids,
            existing_license=license_id,
        )
        meta = work_stage / f"{name}.furinfo.toml"
        out_fur = pkg_dir / f"{name}-{version}-1-x86_64.fur"
        write_furinfo(
            meta,
            name=name,
            version=version,
            description=desc,
            license_id=resolved_license,
            source_id=source_ids[0] if source_ids else name,
            dependencies=[],
            config_files=resolved_configs,
        )
        cmd = [
            "pack",
            "--staging",
            str(staging),
            "--metadata",
            str(meta),
            "--output",
            str(out_fur),
            "--sign-key",
            str(dev_key),
            "--json",
        ]
        if allow_priv:
            cmd.append("--allow-privileged-bits")
        res = json.loads(run_furpkg(furpkg_cmd, cmd))
        packed_furs.append(
            {
                "name": name,
                "version": version,
                "license": resolved_license,
                "path": str(out_fur),
                "sha256": res["archive_sha256"],
                "file_count": res["file_count"],
                "config_file_count": len(resolved_configs),
                "privileged": allow_priv,
            }
        )
        return out_fur

    # 1. Pack `furrbyte-base-layout` (FHS dirs + UsrMerge symlinks + lib64 dynamic loader symlinks)
    st_layout = work_stage / "st-layout"
    for d in (
        "boot", "boot/efi", "boot/grub", "dev", "etc", "home", "home/furuser", "media",
        "mnt", "opt", "proc", "root", "run", "srv", "sys", "tmp",
        "usr", "usr/bin", "usr/include", "usr/lib", "usr/sbin", "usr/share",
        "var", "var/cache", "var/lib", "var/log", "var/tmp", "lib64",
    ):
        (st_layout / d).mkdir(parents=True, exist_ok=True)
    os.symlink("usr/bin", st_layout / "bin")
    os.symlink("usr/lib", st_layout / "lib")
    os.symlink("usr/sbin", st_layout / "sbin")
    os.symlink("../lib/ld-linux-x86-64.so.2", st_layout / "lib64/ld-linux-x86-64.so.2")
    os.symlink("../lib/ld-linux-x86-64.so.2", st_layout / "lib64/ld-lsb-x86-64.so.3")
    layout_fur = pack_one("furrbyte-base-layout", "0.1.0", "Furrbyte FHS & UsrMerge base directory layout", st_layout)

    # 2. Pack audited Stage 0-2 bootstrap-seed files in clean logical chunks (keeping each .fur compact)
    install_order: list[tuple[Path, bool]] = [(layout_fur, False)]
    if residuals:
        buckets: dict[str, list[str]] = {}
        for rel in residuals:
            if rel.startswith(("usr/lib/python", "usr/include/python")):
                b = "furrbyte-seed-python"
            elif rel.startswith("usr/lib/perl5"):
                b = "furrbyte-seed-perl"
            elif rel.startswith(("usr/share/terminfo", "usr/share/zoneinfo", "usr/share/i18n", "usr/share/locale")):
                b = "furrbyte-seed-data"
            elif rel.startswith(("usr/share/doc", "usr/share/man", "usr/share/info", "usr/share/texi2any")):
                b = "furrbyte-seed-docs"
            elif rel.startswith(("usr/include", "usr/lib/gcc", "usr/x86_64-furrbyte-linux-gnu", "usr/lib/ldscripts")):
                b = "furrbyte-seed-toolchain"
            else:
                b = "furrbyte-seed-core"
            buckets.setdefault(b, []).append(rel)
        for bname, blist in sorted(buckets.items()):
            st_res = work_stage / f"st-{bname}"
            st_res.mkdir(parents=True, exist_ok=True)
            for rel in blist:
                src = baseline_rootfs / rel
                if src.exists() or src.is_symlink():
                    copy_entry(src, st_res / rel)
            res_fur = pack_one(bname, "0.1.0", f"Audited Stage 0-2 bootstrap-carried base files ({bname})", st_res)
            install_order.append((res_fur, False))

    # 3. Pack each Stage 3 package (using fresh M2 `.fur` for zlib/bzip2/xz/gzip!)
    for step in stage3_steps:
        sid = step["id"]
        if sid in M2_OVERRIDE_PACKAGES:
            # Re-pack with empty deps or install alongside glibc/bash (glibc & bash are installed first!)
            dst_fur = pkg_dir / m2_furs[sid].name
            shutil.copy2(m2_furs[sid], dst_fur)
            insp = json.loads(run_furpkg(furpkg_cmd, ["inspect", str(dst_fur), "--pubkey", str(dev_pub), "--json"]))
            packed_furs.append(
                {
                    "name": sid,
                    "version": insp["info"]["version"],
                    "path": str(dst_fur),
                    "sha256": insp["archive_sha256"],
                    "file_count": len(insp["files"]),
                    "privileged": False,
                    "source": "m2-offline-build",
                }
            )
            install_order.append((dst_fur, False))
            continue

        rel_list = files_by_owner.get(sid, [])
        if not rel_list:
            continue
        st_pkg = work_stage / f"st-{sid}"
        st_pkg.mkdir(parents=True, exist_ok=True)
        copied = 0
        for rel in rel_list:
            src = baseline_rootfs / rel
            if src.exists() or src.is_symlink():
                copy_entry(src, st_pkg / rel)
                copied += 1
        if copied == 0:
            continue
        src_ids = step.get("sources", [])
        ver = ver_by_src.get(src_ids[0], "1.0") if src_ids else "1.0"
        allow_priv = sid in PRIVILEGED_PACKAGES
        fur_p = pack_one(
            sid,
            ver,
            f"Furrbyte Stage 3 base package: {sid}",
            st_pkg,
            allow_priv=allow_priv,
            source_ids=src_ids,
        )
        install_order.append((fur_p, allow_priv))

    # 4. Pack Stage 4 kernel & system config
    for pkg_name, ver, desc, cfgs in (
        ("furrbyte-linux-kernel", "6.18.10", "Furrbyte Linux 6.18.10 LTS kernel and modules", []),
        (
            "furrbyte-system-config",
            "0.1.0",
            "Furrbyte base system configuration, users, systemd defaults, and GRUB EFI payload",
            ["etc/fstab", "etc/hostname", "etc/hosts", "etc/os-release"],
        ),
    ):
        rel_list = files_by_owner.get(pkg_name, [])
        st_s4 = work_stage / f"st-{pkg_name}"
        st_s4.mkdir(parents=True, exist_ok=True)
        for rel in rel_list:
            src = baseline_rootfs / rel
            if src.exists() or src.is_symlink():
                copy_entry(src, st_s4 / rel)
        # Ensure GRUB EFI binary is included in system-config if present
        if pkg_name == "furrbyte-system-config":
            efi_src = baseline_rootfs / "boot/efi-bootx64.efi"
            if efi_src.is_file() and not (st_s4 / "boot/efi-bootx64.efi").exists():
                copy_entry(efi_src, st_s4 / "boot/efi-bootx64.efi")
        present_cfgs = [c for c in cfgs if (st_s4 / c).is_file()]
        fur_p = pack_one(pkg_name, ver, desc, st_s4, config_files=present_cfgs)
        install_order.append((fur_p, False))

    # 5. Pack native Rust `furrbyte-furpkg` (`furpkg` + `furrepo` + pinned public keys only!)
    st_fp = work_stage / "st-furpkg"
    (st_fp / "usr/bin").mkdir(parents=True, exist_ok=True)
    (st_fp / "etc/furpkg").mkdir(parents=True, exist_ok=True)
    copy_entry(furpkg_bin, st_fp / "usr/bin/furpkg")
    copy_entry(furrepo_bin, st_fp / "usr/bin/furrepo")
    copy_entry(dev_pub, st_fp / "etc/furpkg/dev-pkg.pub")
    copy_entry(tuf_root_pub, st_fp / "etc/furpkg/dev-repo-root.json")
    os.chmod(st_fp / "usr/bin/furpkg", 0o755)
    os.chmod(st_fp / "usr/bin/furrepo", 0o755)
    fp_fur = pack_one(
        "furrbyte-furpkg",
        "0.1.0",
        "Furrbyte native Rust package manager (furpkg) and TUF repository tool (furrepo)",
        st_fp,
    )
    install_order.append((fp_fur, False))

    # Ensure M2 packages with runtime deps (`gzip` depends on `glibc`, `bash`) install AFTER `glibc` and `bash`!
    def sort_key(item: tuple[Path, bool]) -> tuple[int, str]:
        n = item[0].name
        if n.startswith("furrbyte-base-layout-"):
            return (0, n)
        if n.startswith("glibc-"):
            return (1, n)
        if n.startswith("bash-"):
            return (2, n)
        if any(n.startswith(f"{m}-") for m in M2_OVERRIDE_PACKAGES):
            return (4, n)
        return (3, n)

    install_order.sort(key=sort_key)

    print(f"[M3.3] Packed {len(install_order)} signed .fur packages; assembling fresh rootfs at {new_rootfs}...")
    run_furpkg(furpkg_cmd, ["init", "--root", str(new_rootfs)])

    # Install every signed `.fur` package through `furpkg install` inside `podman unshare` so ownership/modes stay clean!
    for idx, (fur_path, allow_priv) in enumerate(install_order, start=1):
        iargs = ["install", "--root", str(new_rootfs), str(fur_path), "--pubkey", str(dev_pub)]
        if allow_priv:
            iargs.append("--allow-privileged-bits")
        run_furpkg(furpkg_cmd, iargs)
        if idx % 15 == 0 or idx == len(install_order):
            print(f"  installed {idx}/{len(install_order)}: {fur_path.name}")

    # Verify M2-built packages (`gzip`, `zlib`, `bzip2`, `xz`) & `furrbyte-furpkg` via `furpkg verify-installed`
    for check_pkg in ("gzip", "zlib", "bzip2", "xz", "furrbyte-furpkg"):
        out = run_furpkg(furpkg_cmd, ["verify-installed", "--root", str(new_rootfs), check_pkg])
        print(" ", out.strip())

    # Post-assembly documented runtime setup & generated cache regeneration (`etc/ld.so.cache`)
    print("[M3.3] Regenerating documented /etc/ld.so.cache and runtime permissions...")
    _run_rootless(
        [
            "bash", "-c",
            f"""
            set -euo pipefail
            R={shlex.quote(str(new_rootfs))}
            chmod 1777 "$R/tmp" "$R/var/tmp"
            chmod 0750 "$R/root"
            [ -f "$R/etc/shadow" ] && chmod 0600 "$R/etc/shadow"
            mkdir -p "$R/home/furuser" "$R/var/cache/ldconfig"
            chown -R 1000:1000 "$R/home/furuser"
            /usr/sbin/ldconfig -r "$R"
            test -s "$R/etc/ld.so.cache"
            """
        ],
        check=True,
    )

    # Assemble bootable GPT/UEFI disk image `$WS/artifacts/m3.3/furrbyte-m33-x86_64.img`
    img_path = out_dir / "furrbyte-m33-x86_64.img"
    esp_img = img_stage / "esp.fat32.img"
    root_img = img_stage / "root.ext4.img"
    esp_mib = 128
    esp_start = 2048
    esp_secs = esp_mib * 2048
    root_start = esp_start + esp_secs

    du_out = _run_rootless(["du", "-sm", str(new_rootfs)], capture_output=True, text=True, check=True).stdout
    used_mib = int(du_out.strip().split()[0])
    root_mib = max(3072, used_mib + 1024)
    root_secs = root_mib * 2048
    total_secs = root_start + root_secs + 2048

    print(f"[M3.3] Building UEFI GPT disk image ({root_mib} MiB rootfs, {used_mib} MiB used) -> {img_path}")
    subprocess.run(["truncate", "-s", f"{esp_mib}M", str(esp_img)], check=True)
    subprocess.run(["mkfs.vfat", "-F", "32", "-n", "FURRBYTEESP", "-i", "F0000001", str(esp_img)], check=True, stdout=subprocess.DEVNULL)
    env_mt = {**os.environ, "MTOOLS_SKIP_CHECK": "1"}
    subprocess.run(["mmd", "-i", str(esp_img), "::/EFI", "::/EFI/BOOT", "::/EFI/furrbyte"], env=env_mt, check=True)
    efi_bin = new_rootfs / "boot/efi-bootx64.efi"
    subprocess.run(["mcopy", "-i", str(esp_img), str(efi_bin), "::/EFI/BOOT/BOOTX64.EFI"], env=env_mt, check=True)
    subprocess.run(["mcopy", "-i", str(esp_img), str(efi_bin), "::/EFI/furrbyte/grubx64.efi"], env=env_mt, check=True)

    subprocess.run(["truncate", "-s", f"{root_mib}M", str(root_img)], check=True)
    _run_rootless(
        ["mke2fs", "-q", "-t", "ext4", "-L", "FURRBYTE_ROOT", "-U", "f0000001-0001-4000-a000-000000000003", "-d", str(new_rootfs), str(root_img)],
        check=True,
    )
    subprocess.run(["e2fsck", "-fn", str(root_img)], check=True, stdout=subprocess.DEVNULL)

    tmp_img = img_stage / "furrbyte-m33-x86_64.img.tmp"
    subprocess.run(["truncate", "-s", str(total_secs * 512), str(tmp_img)], check=True)
    sfdisk_script = (
        f"label: gpt\nlabel-id: {FURRBYTE_DISK_GUID}\nunit: sectors\nfirst-lba: 2048\n\n"
        f'part1 : start={esp_start}, size={esp_secs}, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, uuid={FURRBYTE_ESP_PARTUUID}, name="FURRBYTE-ESP"\n'
        f'part2 : start={root_start}, size={root_secs}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, uuid={FURRBYTE_ROOT_PARTUUID}, name="FURRBYTE-ROOT"\n'
    )
    subprocess.run(["sfdisk", "--no-reread", str(tmp_img)], input=sfdisk_script, text=True, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["dd", f"if={esp_img}", f"of={tmp_img}", "bs=512", f"seek={esp_start}", "conv=notrunc", "status=none"], check=True)
    subprocess.run(["dd", f"if={root_img}", f"of={tmp_img}", "bs=512", f"seek={root_start}", "conv=notrunc", "status=none"], check=True)
    tmp_img.rename(img_path)

    h = hashlib.sha256()
    with open(img_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    img_sha = h.hexdigest()
    (out_dir / "furrbyte-m33-x86_64.img.sha256").write_text(f"{img_sha}  furrbyte-m33-x86_64.img\n", encoding="utf-8")

    # Clean heavy temporary staging dirs
    _run_rootless(["rm", "-rf", str(work_stage), str(img_stage)], check=True)

    report = {
        "schema_version": 1,
        "assembled_at_utc": datetime.now(timezone.utc).isoformat(),
        "rootfs_path": str(new_rootfs),
        "image_path": str(img_path),
        "image_sha256": img_sha,
        "package_count": len(packed_furs),
        "m2_override_packages": sorted(M2_OVERRIDE_PACKAGES),
        "privileged_packages": sorted(PRIVILEGED_PACKAGES),
        "generated_caches_excluded": sorted(GENERATED_CACHES),
        "stage2_bootstrap_residuals_count": len(residuals),
        "packages": packed_furs,
    }
    (out_dir / "m33-assembly-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"M33_PACKAGED_IMAGE_OK packages={len(packed_furs)} sha256={img_sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""M1.4+ Stage 2 (chroot-temp-tools), Stage 3 (base-system), and Stage 4 (kernel-boot) runner & verifier."""

from __future__ import annotations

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
from furrbyte_build.temp_tools import M1_3_STAGE
from furrbyte_build.toolchain import (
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
    compute_step_fingerprint,
)
from furrbyte_build.verify import stage_verified_inputs, verify_sources
from furrbyte_build.workspace import WORKSPACE_SUBDIRS, validate_workspace

STAGE2_NAME = "chroot-temp-tools"
STAGE3_NAME = "base-system"
STAGE4_NAME = "kernel-boot"
DEFAULT_CHROOT_JOBS = 20

DEFAULT_HARDENING_CFLAGS = "-O2 -pipe -D_FORTIFY_SOURCE=2 -fstack-clash-protection -fcf-protection=full"
DEFAULT_HARDENING_CXXFLAGS = DEFAULT_HARDENING_CFLAGS
DEFAULT_HARDENING_LDFLAGS = "-Wl,-z,relro,-z,now"
# Low-level toolchain/freestanding steps manage their own hardening/flags directly.
STAGE3_HARDENING_EXEMPT: frozenset[str] = frozenset({"glibc", "gcc", "grub-efi"})

STAGE_STATE_SUBDIRS: dict[str, str] = {
    STAGE2_NAME: "stage2",
    STAGE3_NAME: "stage3",
    STAGE4_NAME: "stage4",
}

STAGE2_RECIPES: dict[str, str] = {
    "gettext-temp": "01-gettext-temp.sh",
    "bison-temp": "02-bison-temp.sh",
    "perl-temp": "03-perl-temp.sh",
    "python-temp": "04-python-temp.sh",
    "texinfo-temp": "05-texinfo-temp.sh",
    "util-linux-temp": "06-util-linux-temp.sh",
}

STAGE3_RECIPES: dict[str, str] = {
    "iana-etc": "01-iana-etc.sh",
    "tzdata": "02-tzdata.sh",
    "glibc": "03-glibc.sh",
    "zlib": "04-zlib.sh",
    "bzip2": "05-bzip2.sh",
    "xz": "06-xz.sh",
    "lz4": "07-lz4.sh",
    "zstd": "08-zstd.sh",
    "file": "09-file.sh",
    "readline": "10-readline.sh",
    "m4": "11-m4.sh",
    "bc": "12-bc.sh",
    "flex": "13-flex.sh",
    "pkgconf": "14-pkgconf.sh",
    "binutils": "15-binutils.sh",
    "gmp": "16-gmp.sh",
    "mpfr": "17-mpfr.sh",
    "mpc": "18-mpc.sh",
    "attr": "19-attr.sh",
    "acl": "20-acl.sh",
    "libcap": "21-libcap.sh",
    "libxcrypt": "22-libxcrypt.sh",
    "shadow": "23-shadow.sh",
    "gcc": "24-gcc.sh",
    "ncurses": "25-ncurses.sh",
    "sed": "26-sed.sh",
    "psmisc": "27-psmisc.sh",
    "gettext": "28-gettext.sh",
    "bison": "29-bison.sh",
    "grep": "30-grep.sh",
    "bash": "31-bash.sh",
    "libtool": "32-libtool.sh",
    "gdbm": "33-gdbm.sh",
    "gperf": "34-gperf.sh",
    "expat": "35-expat.sh",
    "perl": "36-perl.sh",
    "autoconf": "37-autoconf.sh",
    "automake": "38-automake.sh",
    "openssl": "39-openssl.sh",
    "elfutils": "40-elfutils.sh",
    "libffi": "41-libffi.sh",
    "python": "42-python.sh",
    "flit-core": "43-flit-core.sh",
    "packaging": "44-packaging.sh",
    "wheel": "45-wheel.sh",
    "setuptools": "46-setuptools.sh",
    "ninja": "47-ninja.sh",
    "meson": "48-meson.sh",
    "kmod": "49-kmod.sh",
    "coreutils": "50-coreutils.sh",
    "diffutils": "51-diffutils.sh",
    "gawk": "52-gawk.sh",
    "findutils": "53-findutils.sh",
    "gzip": "54-gzip.sh",
    "iproute2": "55-iproute2.sh",
    "kbd": "56-kbd.sh",
    "make": "57-make.sh",
    "patch": "58-patch.sh",
    "tar": "59-tar.sh",
    "texinfo": "60-texinfo.sh",
    "markupsafe": "61-markupsafe.sh",
    "jinja2": "62-jinja2.sh",
    "systemd": "63-systemd.sh",
    "dbus": "64-dbus.sh",
    "util-linux": "65-util-linux.sh",
    "e2fsprogs": "66-e2fsprogs.sh",
    "procps-ng": "67-procps-ng.sh",
    "grub-efi": "68-grub-efi.sh",
}

STAGE4_RECIPES: dict[str, str] = {
    "linux-kernel": "01-linux-kernel.sh",
    "rootfs-config": "02-rootfs-config.sh",
    "uefi-disk-image": "03-uefi-disk-image.sh",
}

STAGE_RECIPES: dict[str, dict[str, str]] = {
    STAGE2_NAME: STAGE2_RECIPES,
    STAGE3_NAME: STAGE3_RECIPES,
    STAGE4_NAME: STAGE4_RECIPES,
}

# Steps executed directly on the host inside podman unshare (not chroot).
HOST_USERNS_STEPS: frozenset[str] = frozenset({"uefi-disk-image"})

BASE_SYSTEM_VERIFIED_ELFS: tuple[str, ...] = (
    "usr/bin/bash",
    "usr/bin/ls",
    "usr/bin/systemctl",
    "usr/lib/systemd/systemd",
    "usr/bin/dbus-daemon",
    "usr/sbin/agetty",
    "usr/bin/login",
    "usr/bin/passwd",
    "usr/bin/mount",
    "usr/sbin/fsck.ext4",
    "usr/sbin/ip",
    "usr/bin/ps",
    "usr/bin/gcc",
    "usr/bin/ld",
    "usr/bin/python3",
    "usr/bin/grub-mkstandalone",
    "usr/bin/kmod",
)

_CHROOT_ENTER_SCRIPT = r"""
set -euo pipefail
LFS="$1"
SOURCES_HOST="$2"
BUILD_HOST="$3"
RECIPES_HOST="$4"
JOBS="$5"
RECIPE_IN_CHROOT="$6"
PHASE="$7"
HARDEN_CFLAGS="${8:-}"
HARDEN_CXXFLAGS="${9:-}"
HARDEN_LDFLAGS="${10:-}"

for d in dev proc sys run sources build recipes; do
  mkdir -p "$LFS/$d"
done

mount -t tmpfs -o mode=0755 tmpfs "$LFS/dev"
mkdir -p "$LFS/dev/pts" "$LFS/dev/shm"
for n in null zero full random urandom tty; do
  touch "$LFS/dev/$n"
  mount --bind "/dev/$n" "$LFS/dev/$n"
done
ln -sf /proc/self/fd "$LFS/dev/fd"
ln -sf /proc/self/fd/0 "$LFS/dev/stdin"
ln -sf /proc/self/fd/1 "$LFS/dev/stdout"
ln -sf /proc/self/fd/2 "$LFS/dev/stderr"
mount -t devpts devpts "$LFS/dev/pts" -o newinstance,ptmxmode=0666,mode=0620,gid=5
ln -sf pts/ptmx "$LFS/dev/ptmx"
mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$LFS/dev/shm"
mount -t proc proc "$LFS/proc"
mount --rbind /sys "$LFS/sys"
mount -t tmpfs -o mode=0755 tmpfs "$LFS/run"
mount --bind "$SOURCES_HOST" "$LFS/sources"
mount -o remount,ro,bind "$LFS/sources"
mount --bind "$BUILD_HOST" "$LFS/build"
mount --bind "$RECIPES_HOST" "$LFS/recipes"
mount -o remount,ro,bind "$LFS/recipes"

ENV_EXTRA=()
[ -n "$HARDEN_CFLAGS" ] && ENV_EXTRA+=("CFLAGS=$HARDEN_CFLAGS")
[ -n "$HARDEN_CXXFLAGS" ] && ENV_EXTRA+=("CXXFLAGS=$HARDEN_CXXFLAGS")
[ -n "$HARDEN_LDFLAGS" ] && ENV_EXTRA+=("LDFLAGS=$HARDEN_LDFLAGS")

exec chroot "$LFS" /usr/bin/env -i \
  HOME=/root \
  TMPDIR=/tmp \
  TERM=xterm-256color \
  PS1='(furrbyte chroot) \u:\w\$ ' \
  LC_ALL=POSIX \
  FORCE_UNSAFE_CONFIGURE=1 \
  SOURCES_DIR=/sources \
  STEP_BUILD_DIR=/build \
  JOBS="$JOBS" \
  MAKEFLAGS="-j$JOBS" \
  PATH=/usr/bin:/usr/sbin \
  "${ENV_EXTRA[@]}" \
  /bin/bash --noprofile --norc "$RECIPE_IN_CHROOT" "$PHASE"
"""


def build_chroot_command(
    workspace: Path,
    recipes_dir: Path,
    step_build_dir: Path,
    recipe_filename: str,
    phase: str,
    jobs: int,
    source_dir: Path | None = None,
    *,
    hardening: bool = False,
) -> list[str]:
    """Construct the rootless `podman unshare` + private mount/pid/net ns + `chroot` command."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    rdir = recipes_dir.resolve()
    if (rdir.parent / "stage2").is_dir() and rdir.name.startswith("stage"):
        recipes_mount = rdir.parent
        recipe_in_chroot = f"/recipes/{rdir.name}/{recipe_filename}"
    else:
        recipes_mount = rdir
        recipe_in_chroot = f"/recipes/{recipe_filename}"
    cmd = [
        "podman",
        "unshare",
        "unshare",
        "--mount",
        "--pid",
        "--net",
        "--fork",
        "bash",
        "-c",
        _CHROOT_ENTER_SCRIPT,
        "furrbyte-chroot",
        str(lfs_root),
        str(source_dir or ws / "sources"),
        str(step_build_dir.resolve()),
        str(recipes_mount),
        str(jobs),
        recipe_in_chroot,
        phase,
    ]
    if hardening:
        cmd.extend([DEFAULT_HARDENING_CFLAGS, DEFAULT_HARDENING_CXXFLAGS, DEFAULT_HARDENING_LDFLAGS])
    return cmd


def _host_unshare_rm_tree(target: Path) -> None:
    """Remove a directory possibly containing subuid-mapped files using `podman unshare`."""
    if not target.exists():
        return
    if shutil.which("podman"):
        proc = subprocess.run(["podman", "unshare", "rm", "-rf", str(target)], check=False)
        if proc.returncode == 0:
            return
    shutil.rmtree(target, ignore_errors=True)


def _step_sentinels(ws: Path, stage: str, step_id: str) -> tuple[Path, ...]:
    """Return expected output paths confirming a cached Stage 2, 3, or 4 step."""
    lfs = ws / "rootfs"
    stage2: dict[str, tuple[Path, ...]] = {
        "gettext-temp": (lfs / "usr" / "bin" / "msgfmt", lfs / "usr" / "bin" / "xgettext"),
        "bison-temp": (lfs / "usr" / "bin" / "bison",),
        "perl-temp": (lfs / "usr" / "bin" / "perl",),
        "python-temp": (lfs / "usr" / "bin" / "python3",),
        "texinfo-temp": (lfs / "usr" / "bin" / "makeinfo",),
        "util-linux-temp": (lfs / "usr" / "sbin" / "agetty", lfs / "usr" / "bin" / "mount"),
    }
    stage3: dict[str, tuple[Path, ...]] = {
        "iana-etc": (lfs / "etc" / "services", lfs / "etc" / "protocols"),
        "tzdata": (lfs / "usr" / "share" / "zoneinfo" / "UTC", lfs / "etc" / "localtime"),
        "glibc": (lfs / "usr" / "lib" / "libc.so.6", lfs / "usr" / "bin" / "localedef"),
        "zlib": (lfs / "usr" / "lib" / "libz.so.1",),
        "bzip2": (lfs / "usr" / "bin" / "bzip2", lfs / "usr" / "lib" / "libbz2.so.1"),
        "xz": (lfs / "usr" / "bin" / "xz", lfs / "usr" / "lib" / "liblzma.so.5"),
        "lz4": (lfs / "usr" / "bin" / "lz4", lfs / "usr" / "lib" / "liblz4.so.1"),
        "zstd": (lfs / "usr" / "bin" / "zstd", lfs / "usr" / "lib" / "libzstd.so.1"),
        "file": (lfs / "usr" / "bin" / "file", lfs / "usr" / "lib" / "libmagic.so.1"),
        "readline": (lfs / "usr" / "lib" / "libreadline.so.8",),
        "m4": (lfs / "usr" / "bin" / "m4",),
        "bc": (lfs / "usr" / "bin" / "bc",),
        "flex": (lfs / "usr" / "bin" / "flex", lfs / "usr" / "bin" / "lex"),
        "pkgconf": (lfs / "usr" / "bin" / "pkgconf", lfs / "usr" / "bin" / "pkg-config"),
        "binutils": (lfs / "usr" / "bin" / "ld", lfs / "usr" / "bin" / "as"),
        "gmp": (lfs / "usr" / "lib" / "libgmp.so.10",),
        "mpfr": (lfs / "usr" / "lib" / "libmpfr.so.6",),
        "mpc": (lfs / "usr" / "lib" / "libmpc.so.3",),
        "attr": (lfs / "usr" / "lib" / "libattr.so.1",),
        "acl": (lfs / "usr" / "lib" / "libacl.so.1",),
        "libcap": (lfs / "usr" / "lib" / "libcap.so.2",),
        "libxcrypt": (lfs / "usr" / "lib" / "libcrypt.so.2", lfs / "usr" / "lib" / "libcrypt.so.1"),
        "shadow": (lfs / "usr" / "bin" / "login", lfs / "usr" / "bin" / "passwd", lfs / "usr" / "sbin" / "useradd"),
        "gcc": (lfs / "usr" / "bin" / "gcc", lfs / "usr" / "bin" / "g++"),
        "ncurses": (lfs / "usr" / "lib" / "libncursesw.so.6", lfs / "usr" / "lib" / "libncurses.so"),
        "sed": (lfs / "usr" / "bin" / "sed",),
        "psmisc": (lfs / "usr" / "bin" / "fuser", lfs / "usr" / "bin" / "killall"),
        "gettext": (lfs / "usr" / "bin" / "msgfmt", lfs / "usr" / "lib" / "preloadable_libintl.so"),
        "bison": (lfs / "usr" / "bin" / "bison",),
        "grep": (lfs / "usr" / "bin" / "grep",),
        "bash": (lfs / "usr" / "bin" / "bash",),
        "libtool": (lfs / "usr" / "bin" / "libtool", lfs / "usr" / "lib" / "libltdl.so"),
        "gdbm": (lfs / "usr" / "lib" / "libgdbm.so",),
        "gperf": (lfs / "usr" / "bin" / "gperf",),
        "expat": (lfs / "usr" / "lib" / "libexpat.so.1",),
        "perl": (lfs / "usr" / "bin" / "perl",),
        "autoconf": (lfs / "usr" / "bin" / "autoconf",),
        "automake": (lfs / "usr" / "bin" / "automake",),
        "openssl": (lfs / "usr" / "bin" / "openssl", lfs / "usr" / "lib" / "libssl.so.3"),
        "elfutils": (lfs / "usr" / "lib" / "libelf.so.1",),
        "libffi": (lfs / "usr" / "lib" / "libffi.so.8",),
        "python": (lfs / "usr" / "bin" / "python3", lfs / "usr" / "bin" / "pip3"),
        "flit-core": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "flit_core" / "__init__.py",),
        "packaging": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "packaging" / "__init__.py",),
        "wheel": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "wheel" / "__init__.py",),
        "setuptools": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "setuptools" / "__init__.py",),
        "ninja": (lfs / "usr" / "bin" / "ninja",),
        "meson": (lfs / "usr" / "bin" / "meson",),
        "kmod": (lfs / "usr" / "bin" / "kmod", lfs / "usr" / "lib" / "libkmod.so"),
        "coreutils": (lfs / "usr" / "bin" / "ls", lfs / "usr" / "sbin" / "chroot"),
        "diffutils": (lfs / "usr" / "bin" / "diff",),
        "gawk": (lfs / "usr" / "bin" / "gawk",),
        "findutils": (lfs / "usr" / "bin" / "find",),
        "gzip": (lfs / "usr" / "bin" / "gzip",),
        "iproute2": (lfs / "usr" / "sbin" / "ip",),
        "kbd": (lfs / "usr" / "bin" / "loadkeys",),
        "make": (lfs / "usr" / "bin" / "make",),
        "patch": (lfs / "usr" / "bin" / "patch",),
        "tar": (lfs / "usr" / "bin" / "tar",),
        "texinfo": (lfs / "usr" / "bin" / "makeinfo",),
        "markupsafe": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "markupsafe" / "__init__.py",),
        "jinja2": (lfs / "usr" / "lib" / "python3.14" / "site-packages" / "jinja2" / "__init__.py",),
        "systemd": (lfs / "usr" / "lib" / "systemd" / "systemd", lfs / "usr" / "bin" / "systemctl"),
        "dbus": (lfs / "usr" / "bin" / "dbus-daemon",),
        "util-linux": (lfs / "usr" / "sbin" / "agetty", lfs / "usr" / "bin" / "mount"),
        "e2fsprogs": (lfs / "usr" / "sbin" / "fsck.ext4",),
        "procps-ng": (lfs / "usr" / "bin" / "ps",),
        "grub-efi": (lfs / "usr" / "bin" / "grub-mkstandalone",),
    }
    stage4: dict[str, tuple[Path, ...]] = {
        "linux-kernel": (lfs / "boot" / "vmlinuz-6.18.10-furrbyte",),
        "rootfs-config": (lfs / "etc" / "os-release", lfs / "etc" / "fstab", lfs / "sbin" / "init"),
        "uefi-disk-image": (ws / "artifacts" / "m1.5" / "furrbyte-m1-x86_64.img",),
    }
    by_stage = {STAGE2_NAME: stage2, STAGE3_NAME: stage3, STAGE4_NAME: stage4}
    return by_stage.get(stage, {}).get(step_id, ())


def _verify_prev_stage_gate(ws: Path, stage: str) -> tuple[str | None, list[str]]:
    """Verify prerequisite stamp from the immediately preceding stage."""
    if stage == STAGE2_NAME:
        stamp_file = ws / "manifests" / "m1.3" / "gcc-pass2.stamp.json"
        req_name = f"{M1_3_STAGE}:gcc-pass2"
    elif stage == STAGE3_NAME:
        stamp_file = ws / "manifests" / "stage2" / "util-linux-temp.stamp.json"
        req_name = f"{STAGE2_NAME}:util-linux-temp"
    elif stage == STAGE4_NAME:
        stamp_file = ws / "manifests" / "stage3" / "grub-efi.stamp.json"
        req_name = f"{STAGE3_NAME}:grub-efi"
    else:
        return None, [f"Unsupported chroot stage '{stage}'"]

    stamp = _read_stamp(stamp_file)
    if not stamp or stamp.get("status") != "completed":
        return None, [f"Prerequisite stage step '{req_name}' is missing or incomplete ({stamp_file})."]
    return str(stamp.get("input_fingerprint", "")), []


def _validate_stage_source_completeness(
    ws: Path,
    stage: str,
    stage_order: list[str],
    stage_steps: dict[str, BuildStep],
    src_map: dict[str, SourceEntry],
    recipe_paths: dict[str, Path],
) -> tuple[list[dict[str, str]], list[str]]:
    """Verify every archive/patch required by stage steps or recipes is pinned and present."""
    errors: list[str] = []
    known_filenames = {s.filename for s in src_map.values()}
    verified_sources: list[dict[str, str]] = []
    seen_src_ids: set[str] = set()

    for sid in stage_order:
        step = stage_steps[sid]
        for src_id in step.sources:
            entry = src_map.get(src_id)
            if entry is None:
                errors.append(f"Stage '{stage}' step '{sid}' references unknown source '{src_id}'.")
                continue
            src_file = ws / "sources" / entry.filename
            if not src_file.is_file():
                errors.append(f"Stage '{stage}' step '{sid}' missing source file on disk: {src_file}")
            if src_id not in seen_src_ids:
                seen_src_ids.add(src_id)
                verified_sources.append({"id": src_id, "version": entry.version, "filename": entry.filename, "sha256": entry.sha256})

        rtext = recipe_paths[sid].read_text(encoding="utf-8", errors="replace")
        for ref in re.findall(r'(?:\$\{SOURCES_DIR\}|ARCHIVE_NAME=)"?/?"?([A-Za-z0-9._+-]+\.(?:tar\.(?:xz|gz|bz2|zst)|tgz|patch))', rtext):
            if ref not in known_filenames:
                errors.append(f"Recipe {recipe_paths[sid].name} references unpinned archive/patch '{ref}'.")
    return verified_sources, errors


_SNAPSHOT_SCRIPT = r"""
import json, os, stat, sys
from pathlib import Path
root = Path(sys.argv[1])
skip = {"dev", "proc", "sys", "run", "sources", "build", "recipes", "tmp", "tools"}
out = {}
for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
    rel_dir = Path(dirpath).relative_to(root)
    if rel_dir == Path("."):
        dirnames[:] = [d for d in dirnames if d not in skip]
    for name in filenames:
        full = Path(dirpath) / name
        rel = str(full.relative_to(root)).replace("\\", "/")
        st = os.lstat(full)
        is_lnk = stat.S_ISLNK(st.st_mode)
        out[rel] = {
            "type": "link" if is_lnk else "file",
            "mode": oct(st.st_mode & 0o7777),
            "uid": st.st_uid,
            "gid": st.st_gid,
            "size": st.st_size,
            "target": os.readlink(full) if is_lnk else None,
        }
sys.stdout.write(json.dumps(out))
"""


def _snapshot_rootfs_files(lfs_root: Path) -> dict[str, dict[str, Any]]:
    """Capture rootfs regular files and symlinks (using podman unshare when available)."""
    if not lfs_root.is_dir():
        return {}
    if platform.system() == "Linux" and shutil.which("podman"):
        proc = subprocess.run(
            ["podman", "unshare", "python3", "-c", _SNAPSHOT_SCRIPT, str(lfs_root)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    skip = {"dev", "proc", "sys", "run", "sources", "build", "recipes", "tmp", "tools"}
    out: dict[str, dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(lfs_root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(lfs_root)
        if rel_dir == Path("."):
            dirnames[:] = [d for d in dirnames if d not in skip]
        for name in filenames:
            full = Path(dirpath) / name
            rel = str(full.relative_to(lfs_root)).replace("\\", "/")
            try:
                st = os.lstat(full)
            except OSError:
                continue
            is_lnk = full.is_symlink()
            out[rel] = {
                "type": "link" if is_lnk else "file",
                "mode": oct(st.st_mode & 0o7777),
                "uid": st.st_uid,
                "gid": st.st_gid,
                "size": st.st_size,
                "target": os.readlink(full) if is_lnk else None,
            }
    return out


def diff_rootfs_snapshots(
    before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Compute installed/modified/removed rootfs file entries between two snapshots."""
    added = [
        {"path": p, **after[p]}
        for p in sorted(after.keys() - before.keys())
    ]
    removed = [p for p in sorted(before.keys() - after.keys())]
    modified = [
        {"path": p, **after[p]}
        for p in sorted(before.keys() & after.keys())
        if before[p] != after[p]
    ]
    return {
        "counts": {"added": len(added), "modified": len(modified), "removed": len(removed)},
        "added": added,
        "modified": modified,
        "removed": removed,
    }


def _collect_upstream_dep_fingerprints(ws: Path, dep_ids: list[str]) -> dict[str, str]:
    """Read upstream stamps across m1.3/stage2/stage3 to detect input drift."""
    result: dict[str, str] = {}
    search_dirs = ("m1.3", "stage2", "stage3", "stage4")
    for dep in dep_ids:
        for sdir in search_dirs:
            st = _read_stamp(ws / "manifests" / sdir / f"{dep}.stamp.json")
            if st and st.get("status") == "completed":
                result[dep] = str(st.get("input_fingerprint", ""))
                break
    return result


def build_stage(
    stage: str,
    workspace: Path,
    sources_path: Path,
    plan_path: Path,
    keyring_dir: Path,
    *,
    jobs: int = DEFAULT_CHROOT_JOBS,
    step_only: str | None = None,
    force: bool = False,
    keep_build_dir: bool = False,
    repo_root: Path | None = None,
    skip_prechecks: bool = False,
) -> ToolchainBuildReport:
    """Execute Stage 2, Stage 3, or Stage 4 sequentially inside rootless userns chroot."""
    effective_repo = (repo_root or _find_repo_root()).resolve()
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    state_tag = STAGE_STATE_SUBDIRS.get(stage, stage)
    state_dir = ws / "manifests" / state_tag
    logs_root = ws / "logs" / state_tag
    manifest_path = state_dir / f"{state_tag}-manifest.json"
    errors: list[str] = []
    results: list[StepBuildResult] = []
    results_by_id: dict[str, StepBuildResult] = {}

    if stage not in STAGE_RECIPES:
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Unsupported stage '{stage}'. Expected one of {sorted(STAGE_RECIPES)}."],
        )

    if jobs < 1:
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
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
            stage=stage,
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
            errs.append(f"Found {man_report.pending_pin_sources} pending-pin sources.")
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=errs,
        )

    _, src_list = load_sources_lock(sources_path)
    src_map: dict[str, SourceEntry] = {s.id: s for s in src_list}
    _, _, all_steps = load_build_plan(plan_path)
    stage_steps: dict[str, BuildStep] = {st.id: st for st in all_steps if st.stage == stage}
    stage_order = [sid for sid in man_report.build_order if sid in stage_steps]

    if step_only and step_only not in stage_steps:
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Unknown {stage} step '{step_only}'. Valid steps: {', '.join(stage_order)}"],
        )

    recipes_dir = effective_repo / "bootstrap" / "recipes" / state_tag
    common_file = recipes_dir / "_common.sh"
    recipe_paths = {sid: recipes_dir / fname for sid, fname in STAGE_RECIPES[stage].items()}
    if not common_file.is_file():
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=[f"Missing shared helper: {common_file}"],
        )
    for sid in stage_order:
        rpath = recipe_paths.get(sid)
        if not rpath or not rpath.is_file():
            return ToolchainBuildReport(
                passed=False,
                stage=stage,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=[f"Missing recipe script for '{sid}': {rpath}"],
            )

    prev_fp, gate_errs = _verify_prev_stage_gate(ws, stage)
    if gate_errs or prev_fp is None:
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=gate_errs,
        )

    verified_stage_sources, src_errs = _validate_stage_source_completeness(
        ws, stage, stage_order, stage_steps, src_map, recipe_paths
    )
    if src_errs:
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
            workspace=str(ws),
            lfs_root=str(lfs_root),
            tools_root=str(tools_root),
            target_triplet=TARGET_TRIPLET,
            jobs=jobs,
            manifest_path=str(manifest_path),
            errors=src_errs,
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
                stage=stage,
                workspace=str(ws),
                lfs_root=str(lfs_root),
                tools_root=str(tools_root),
                target_triplet=TARGET_TRIPLET,
                jobs=jobs,
                manifest_path=str(manifest_path),
                errors=[f"Pre-build {stage} source verification failed:", *ver_report.manifest_errors, *failed_msgs],
            )

    for subdir in WORKSPACE_SUBDIRS:
        (ws / subdir).mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    logs_root.mkdir(parents=True, exist_ok=True)

    common_sha = _sha256_file(common_file)
    kernel_frag = effective_repo / "system" / "kernel" / "m1-x86_64.config"
    kernel_frag_sha = _sha256_file(kernel_frag) if kernel_frag.is_file() else ""
    env_params: dict[str, str] = {
        "stage": stage,
        "target_triplet": TARGET_TRIPLET,
        "lfs_root": str(lfs_root),
        "prev_stage_fingerprint": prev_fp,
    }

    try:
        lock_ctx = acquire_sysroot_lock(ws / "manifests" / ".sysroot.lock")
    except Exception as exc:  # pragma: no cover
        return ToolchainBuildReport(
            passed=False,
            stage=stage,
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
            # Stage 2 initial FHS init script runs cleanly inside chroot before gettext-temp
            if stage == STAGE2_NAME and step_only is None and not (ws / "rootfs" / "etc" / "passwd").is_file():
                init_dir = ws / "build" / state_tag / "_fhs-init"
                init_dir.mkdir(parents=True, exist_ok=True)
                init_cmd = build_chroot_command(ws, recipes_dir, init_dir, "00-init-chroot-fhs.sh", "install", jobs)
                init_proc = subprocess.run(
                    init_cmd, capture_output=True, encoding="utf-8", errors="replace", check=False
                )
                (logs_root / "00-init-chroot-fhs.log").write_text(
                    init_proc.stdout + ("\n--- STDERR ---\n" + init_proc.stderr if init_proc.stderr else ""),
                    encoding="utf-8",
                    newline="\n",
                )
                _host_unshare_rm_tree(init_dir)
                if init_proc.returncode != 0:
                    return ToolchainBuildReport(
                        passed=False,
                        stage=stage,
                        workspace=str(ws),
                        lfs_root=str(lfs_root),
                        tools_root=str(tools_root),
                        target_triplet=TARGET_TRIPLET,
                        jobs=jobs,
                        manifest_path=str(manifest_path),
                        errors=[f"Stage 2 FHS initialization failed (exit {init_proc.returncode})."],
                    )

            fingerprints: dict[str, str] = {}
            recipe_hashes: dict[str, str] = {}
            for sid in stage_order:
                step = stage_steps[sid]
                rsha = _sha256_file(recipe_paths[sid])
                recipe_hashes[sid] = rsha
                external_deps = [d for d in step.depends_on if d not in stage_steps]
                dep_fps = _collect_upstream_dep_fingerprints(ws, external_deps)
                for dep in step.depends_on:
                    if dep in fingerprints:
                        dep_fps[dep] = fingerprints[dep]
                step_env = {**env_params, "kernel_config_sha256": kernel_frag_sha} if sid == "linux-kernel" else env_params
                fingerprints[sid] = compute_step_fingerprint(step, src_map, rsha, common_sha, step_env, dep_fps)

            if step_only:
                for dep in stage_steps[step_only].depends_on:
                    if dep not in stage_steps:
                        continue
                    dep_stamp = _read_stamp(state_dir / f"{dep}.stamp.json")
                    if not _is_stamp_valid(dep_stamp, fingerprints[dep], _step_sentinels(ws, stage, dep)):
                        errors.append(
                            f"Cannot run step '{step_only}' alone: prerequisite '{dep}' is missing or stale."
                        )
                if errors:
                    return ToolchainBuildReport(
                        passed=False,
                        stage=stage,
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
                sentinels = _step_sentinels(ws, stage, sid)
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
                step_build_dir = ws / "build" / state_tag / sid
                step_build_dir.mkdir(parents=True, exist_ok=True)
                step_log_dir = logs_root / sid
                step_log_dir.mkdir(parents=True, exist_ok=True)

                stage_verified_inputs(ws / "sources", Path(inputs_dir), (src_map[k] for k in step.sources))
                track_files = stage in (STAGE3_NAME, STAGE4_NAME) and sid not in HOST_USERNS_STEPS
                before_snapshot = _snapshot_rootfs_files(lfs_root) if track_files else None

                phases_done: list[StepPhaseResult] = []
                step_failed_msg = ""
                for phase in STEP_PHASES:
                    phase_log = step_log_dir / f"{phase}.log"
                    started = time.monotonic()
                    if sid in HOST_USERNS_STEPS:
                        cmd = ["bash", "--noprofile", "--norc", str(rpath), phase]
                        run_env: dict[str, str] | None = {
                            "HOME": str(ws / "tmp"),
                            "TMPDIR": str(ws / "tmp"),
                            "LC_ALL": "POSIX",
                            "FURRBYTE_WORKSPACE": str(ws),
                            "LFS": str(lfs_root),
                            "REPO_ROOT": str(effective_repo),
                            "STEP_BUILD_DIR": str(step_build_dir),
                            "JOBS": str(jobs),
                            "PATH": "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                        }
                    else:
                        use_hardening = stage == STAGE3_NAME and sid not in STAGE3_HARDENING_EXEMPT
                        cmd = build_chroot_command(
                            ws,
                            recipes_dir,
                            step_build_dir,
                            rpath.name,
                            phase,
                            jobs,
                            Path(inputs_dir),
                            hardening=use_hardening,
                        )
                        run_env = None
                        if sid == "linux-kernel" and phase == "configure" and kernel_frag.is_file():
                            shutil.copy2(kernel_frag, step_build_dir / "m1-x86_64.config")
                    try:
                        proc = subprocess.run(
                            cmd,
                            env=run_env,
                            capture_output=True,
                            encoding="utf-8",
                            errors="replace",
                            check=False,
                        )
                        rc = proc.returncode
                        combined = proc.stdout + (f"\n--- STDERR ---\n{proc.stderr}" if proc.stderr else "")
                    except OSError as exc:
                        rc = 127
                        combined = f"Failed launching {stage} step {sid} ({phase}): {exc}\n"

                    elapsed = round(time.monotonic() - started, 3)
                    phase_log.write_text(combined, encoding="utf-8", newline="\n")
                    phases_done.append(
                        StepPhaseResult(
                            phase=phase,
                            status=CheckStatus.PASS if rc == 0 else CheckStatus.FAIL,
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

                upstream_test_meta: dict[str, Any] | None = None
                up_log = step_build_dir / "upstream-test.log"
                if up_log.is_file():
                    shutil.copy2(up_log, step_log_dir / "upstream-test.log")
                up_sum_src = step_build_dir / "glibc-tests.sum"
                if up_sum_src.is_file():
                    shutil.copy2(up_sum_src, step_log_dir / "glibc-tests.sum")
                up_json = step_build_dir / "upstream-test-summary.json"
                if up_json.is_file():
                    up_dir = ws / "artifacts" / state_tag / "upstream-tests"
                    up_dir.mkdir(parents=True, exist_ok=True)
                    dest_up_json = up_dir / f"{sid}.json"
                    shutil.copy2(up_json, dest_up_json)
                    try:
                        upstream_test_meta = json.loads(dest_up_json.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        upstream_test_meta = {"summary_file": str(dest_up_json)}

                files_manifest_path: str | None = None
                file_diff_counts: dict[str, int] | None = None
                if track_files and before_snapshot is not None:
                    after_snapshot = _snapshot_rootfs_files(lfs_root)
                    diff_payload = diff_rootfs_snapshots(before_snapshot, after_snapshot)
                    files_dir = state_dir / "files"
                    files_dir.mkdir(parents=True, exist_ok=True)
                    fmanifest = files_dir / f"{sid}.files.json"
                    fmanifest.write_text(json.dumps(diff_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
                    files_manifest_path = str(fmanifest)
                    file_diff_counts = diff_payload["counts"]

                if not keep_build_dir and step_build_dir.exists():
                    _host_unshare_rm_tree(step_build_dir)

                stamp_payload: dict[str, Any] = {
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
                if files_manifest_path is not None:
                    stamp_payload["files_manifest"] = files_manifest_path
                    stamp_payload["file_diff_counts"] = file_diff_counts
                if upstream_test_meta is not None:
                    stamp_payload["upstream_test"] = upstream_test_meta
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

            # Stage 2 Ch. 7.13 cleanup after all Stage 2 packages succeed
            if stage == STAGE2_NAME and not errors and step_only is None:
                clean_dir = ws / "build" / state_tag / "_cleanup"
                clean_dir.mkdir(parents=True, exist_ok=True)
                clean_cmd = build_chroot_command(ws, recipes_dir, clean_dir, "99-cleanup-stage2.sh", "install", jobs)
                clean_proc = subprocess.run(
                    clean_cmd, capture_output=True, encoding="utf-8", errors="replace", check=False
                )
                (logs_root / "99-cleanup-stage2.log").write_text(
                    clean_proc.stdout + ("\n--- STDERR ---\n" + clean_proc.stderr if clean_proc.stderr else ""),
                    encoding="utf-8",
                    newline="\n",
                )
                _host_unshare_rm_tree(clean_dir)
                if clean_proc.returncode != 0:
                    errors.append(f"Stage 2 Ch. 7.13 cleanup failed (exit {clean_proc.returncode}).")

            steps_summary: dict[str, Any] = {}
            for sid in stage_order:
                st = _read_stamp(state_dir / f"{sid}.stamp.json")
                if st:
                    steps_summary[sid] = st
                elif sid in results_summary_fallback(results_by_id):
                    steps_summary[sid] = results_by_id[sid].to_dict()
                else:
                    steps_summary[sid] = {"step_id": sid, "status": "not-built"}

            manifest_payload = {
                "schema_version": 1,
                "stage": stage,
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "host": {"os": platform.system(), "arch": platform.machine(), "kernel": platform.release()},
                "target_triplet": TARGET_TRIPLET,
                "workspace": str(ws),
                "lfs_root": str(lfs_root),
                "build_params": {"jobs": jobs},
                "verified_stage_sources": verified_stage_sources,
                "step_order": stage_order,
                "steps": steps_summary,
            }
            manifest_path.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    except SysrootLockError as exc:
        errors.append(str(exc))

    return ToolchainBuildReport(
        passed=len(errors) == 0 and all(r.status in ("built", "skipped") for r in results),
        stage=stage,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(tools_root),
        target_triplet=TARGET_TRIPLET,
        jobs=jobs,
        manifest_path=str(manifest_path),
        steps=results,
        errors=errors,
    )


def results_summary_fallback(results_by_id: dict[str, StepBuildResult]) -> dict[str, StepBuildResult]:
    """Return `results_by_id` mapping cleanly for manifest serialization."""
    return results_by_id


def verify_base_system(workspace: Path) -> ToolchainVerifyReport:
    """Verify Stage 3 base-system FHS layout, binaries, ELFs, and zero host/tools leakage."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    readelf_bin = lfs_root / "usr" / "bin" / "readelf"
    target_ld = lfs_root / "usr" / "lib" / "ld-linux-x86-64.so.2"
    artifacts_dir = ws / "artifacts" / "stage3"
    logs_dir = ws / "logs" / "stage3"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "verify-base-system.log"

    checks: list[CheckResult] = []
    artifacts_meta: dict[str, Any] = {}

    missing = [rel for rel in BASE_SYSTEM_VERIFIED_ELFS if not (lfs_root / rel).is_file()]
    tools_removed = not (lfs_root / "tools").exists()
    fhs_ok = all((lfs_root / d).is_dir() for d in ("etc", "usr/bin", "usr/lib", "usr/sbin", "var/log")) and all(
        (lfs_root / s).is_symlink() for s in ("bin", "lib", "sbin")
    )
    if missing or not tools_removed or not fhs_ok:
        checks.append(
            CheckResult(
                "base-system-layout",
                CheckStatus.FAIL,
                f"Layout check failed: missing={missing}, tools_removed={tools_removed}, fhs_ok={fhs_ok}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "base-system-layout",
                CheckStatus.PASS,
                f"All {len(BASE_SYSTEM_VERIFIED_ELFS)} core ELFs present, /tools removed, FHS valid",
            )
        )

    elf_failures: list[str] = []
    dso_failures: list[str] = []
    lib_dir = f"{lfs_root}/usr/lib:{lfs_root}/usr/lib/systemd"
    for rel in BASE_SYSTEM_VERIFIED_ELFS:
        bin_path = lfs_root / rel
        if not bin_path.is_file():
            continue
        if readelf_bin.is_file() and target_ld.is_file():
            readelf_cmd = [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, str(readelf_bin)]
            hdr = subprocess.run([*readelf_cmd, "-h", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            itr = subprocess.run([*readelf_cmd, "-l", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            dyn = subprocess.run([*readelf_cmd, "-d", str(bin_path)], env={"LC_ALL": "POSIX"}, capture_output=True, text=True, check=False).stdout
            allowed_rp = ("/usr/lib/systemd",) if rel in ("usr/bin/systemctl", "usr/lib/systemd/systemd") else ()
            res = analyze_readelf_output(hdr, itr, dyn, workspace_root=str(ws), allowed_rpaths=allowed_rp)
            if not res["valid"]:
                elf_failures.append(f"{rel}: {'; '.join(res['errors'])}")
            for rp in res["rpath_entries"]:
                if "/tools" in rp:
                    elf_failures.append(f"{rel}: forbidden /tools RPATH ({rp})")
        if target_ld.is_file():
            lst = subprocess.run(
                [str(target_ld), "--inhibit-cache", "--library-path", lib_dir, "--list", str(bin_path)],
                env={"LC_ALL": "POSIX"},
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            lres = analyze_loader_list_output(lst.stdout, lfs_root=str(lfs_root))
            if lst.returncode != 0 or not lres["valid"]:
                dso_failures.append(f"{rel}: {'; '.join(lres['errors']) or f'rc={lst.returncode}'}")
            else:
                artifacts_meta[rel] = {"sha256": _sha256_file(bin_path), "dsos": lres["resolved"]}

    if not readelf_bin.is_file() or elf_failures:
        checks.append(CheckResult("base-elf-metadata", CheckStatus.FAIL, f"{elf_failures or ['missing readelf']}"))
    else:
        checks.append(
            CheckResult(
                "base-elf-metadata",
                CheckStatus.PASS,
                f"All {len(BASE_SYSTEM_VERIFIED_ELFS)} ELFs verified ELF64 x86-64, PT_INTERP=/lib64/ld-linux-x86-64.so.2, 0 host/tools RPATH",
            )
        )

    if not target_ld.is_file() or dso_failures:
        checks.append(CheckResult("base-dso-isolation", CheckStatus.FAIL, f"{dso_failures or ['missing ld-linux']}"))
    else:
        checks.append(
            CheckResult(
                "base-dso-isolation",
                CheckStatus.PASS,
                f"All {len(BASE_SYSTEM_VERIFIED_ELFS)} binaries resolve 100% DSOs inside {lfs_root}/usr/lib",
            )
        )

    summary = {status.value: 0 for status in CheckStatus}
    for c in checks:
        summary[c.status.value] += 1
    passed = summary[CheckStatus.FAIL.value] == 0

    report = ToolchainVerifyReport(
        passed=passed,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(lfs_root / "tools"),
        target_triplet=TARGET_TRIPLET,
        checks=checks,
        summary=summary,
        artifacts=artifacts_meta,
        log_path=str(log_path),
    )
    log_path.write_text(
        "\n".join(
            [
                f"Furrbyte Stage 3 Base System Verification ({datetime.now(timezone.utc).isoformat()})",
                f"Status: {'PASS' if passed else 'FAIL'}",
                *[f"  [{c.status.value:4s}] {c.id}: {c.summary}" for c in checks],
                f"Summary: {summary}",
            ]
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (artifacts_dir / "verify-base-system.json").write_text(
        json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report


_CHROOT_ENV_PROBE_SH = r"""#!/usr/bin/env bash
set -euo pipefail
echo "UID=$(id -u)"
echo "GID=$(id -g)"
echo "PID=$$"
echo "PATH=$PATH"
echo "LC_ALL=${LC_ALL:-}"
echo "---UID_MAP---"
cat /proc/self/uid_map
echo "---GID_MAP---"
cat /proc/self/gid_map
echo "---NSPID---"
grep '^NSpid:' /proc/self/status || true
echo "---MOUNTS---"
cat /proc/self/mounts
echo "---BOUNDARIES---"
for p in /etc/debian_version /home/furbuild /mnt/c /usr/lib/x86_64-linux-gnu; do
  if [ -e "$p" ]; then echo "LEAK:$p"; else echo "OK_ABSENT:$p"; fi
done
if ( : > /sources/.ro-probe ) 2>/dev/null; then
  rm -f /sources/.ro-probe
  echo "SOURCES_RO=0"
else
  echo "SOURCES_RO=1"
fi
echo "---VFS---"
test -e /dev/null && echo "DEV_NULL=1" || echo "DEV_NULL=0"
test -e /dev/zero && echo "DEV_ZERO=1" || echo "DEV_ZERO=0"
URAND="$(dd if=/dev/urandom bs=16 count=1 2>/dev/null | wc -c)"
echo "URANDOM_BYTES=$URAND"
PTMX_TGT="$(readlink /dev/ptmx 2>/dev/null || true)"
echo "PTMX_TARGET=$PTMX_TGT"
for d in /dev/shm /run /tmp; do
  if touch "$d/.rw-probe-$$" 2>/dev/null; then
    rm -f "$d/.rw-probe-$$"
    echo "RW_${d}=1"
  else
    echo "RW_${d}=0"
  fi
done
echo "TMP_MODE=$(stat -c '%a' /tmp 2>/dev/null || echo unknown)"
cat > /build/pty_probe.c << 'EOF'
#define _XOPEN_SOURCE 600
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
int main(void) {
  int fd = posix_openpt(O_RDWR | O_NOCTTY);
  if (fd < 0) return 1;
  if (grantpt(fd) != 0 || unlockpt(fd) != 0) { close(fd); return 2; }
  const char *name = ptsname(fd);
  if (!name) { close(fd); return 3; }
  printf("PTY_OPEN_OK=%s\n", name);
  close(fd);
  return 0;
}
EOF
if /usr/bin/gcc /build/pty_probe.c -o /build/pty_probe && /build/pty_probe; then
  :
else
  echo "PTY_OPEN_FAIL=1"
fi
echo "---TOOLS---"
for t in bash gcc g++ as ld readelf; do
  p="$(command -v "$t" 2>/dev/null || true)"
  echo "TOOL:${t}=${p}"
  if [ -n "$p" ] && [ -x /usr/lib/ld-linux-x86-64.so.2 ]; then
    /usr/lib/ld-linux-x86-64.so.2 --inhibit-cache --library-path /usr/lib --list "$p" 2>&1 | sed "s/^/DSO:${t}:/"
  fi
done
echo "CHROOT_PROBE_DONE=1"
"""


def parse_chroot_probe_output(
    stdout: str, *, host_uid: int, host_mounts_after: str, lfs_root: str
) -> dict[str, Any]:
    """Parse structured text output from `_CHROOT_ENV_PROBE_SH` and validate namespace invariants."""
    errors: list[str] = []
    if host_uid == 0:
        errors.append("Host process ran as UID 0; rootless namespace requires unprivileged host user.")

    lines = stdout.splitlines()
    kv: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    cur_sec: str | None = None
    for line in lines:
        if line.startswith("---") and line.endswith("---"):
            cur_sec = line.strip("-")
            sections.setdefault(cur_sec, [])
            continue
        if cur_sec is not None:
            sections[cur_sec].append(line)
        if "=" in line and not line.startswith(("TOOL:", "DSO:", "LEAK:", "OK_ABSENT:")):
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    if kv.get("CHROOT_PROBE_DONE") != "1":
        errors.append("Chroot environment probe did not finish cleanly.")
    if kv.get("UID") != "0" or kv.get("GID") != "0":
        errors.append(f"Expected namespace UID/GID 0 inside chroot, got {kv.get('UID')}:{kv.get('GID')}.")

    uid_map = "\n".join(sections.get("UID_MAP", [])).strip()
    gid_map = "\n".join(sections.get("GID_MAP", [])).strip()
    if not uid_map or ("65536" not in uid_map and "\n" not in uid_map):
        errors.append(f"Unexpected rootless uid_map inside namespace: {uid_map!r}")
    if not gid_map:
        errors.append("Missing gid_map inside namespace.")

    boundaries = sections.get("BOUNDARIES", [])
    leaked_host_paths = [l.split(":", 1)[1] for l in boundaries if l.startswith("LEAK:")]
    if leaked_host_paths:
        errors.append(f"Host filesystem leaked into chroot: {leaked_host_paths}")
    if kv.get("SOURCES_RO") != "1":
        errors.append("/sources inside chroot was not read-only.")

    vfs_lines = "\n".join(sections.get("VFS", []))
    vfs_kv: dict[str, str] = {}
    for line in sections.get("VFS", []):
        if "=" in line:
            k, v = line.split("=", 1)
            vfs_kv[k.strip()] = v.strip()
    if vfs_kv.get("DEV_NULL") != "1" or vfs_kv.get("DEV_ZERO") != "1" or vfs_kv.get("URANDOM_BYTES") != "16":
        errors.append(f"Character device checks failed: {vfs_kv}")
    if vfs_kv.get("PTMX_TARGET") != "pts/ptmx" or "PTY_OPEN_OK=" not in vfs_lines:
        errors.append(f"/dev/pts PTY check failed: {vfs_kv}")
    if (
        vfs_kv.get("RW_/dev/shm") != "1"
        or vfs_kv.get("RW_/run") != "1"
        or vfs_kv.get("RW_/tmp") != "1"
        or vfs_kv.get("TMP_MODE") != "1777"
    ):
        errors.append(f"Virtual/temp writable check failed: {vfs_kv}")

    path_val = kv.get("PATH", "")
    if path_val != "/usr/bin:/usr/sbin" or "/tools" in path_val or kv.get("LC_ALL") != "POSIX":
        errors.append(f"Controlled chroot environment check failed: PATH={path_val!r}, LC_ALL={kv.get('LC_ALL')!r}")

    tools_resolved: dict[str, str] = {}
    dso_leaks: dict[str, list[str]] = {}
    for line in sections.get("TOOLS", []):
        if line.startswith("TOOL:"):
            tname, tpath = line[5:].split("=", 1)
            tools_resolved[tname] = tpath
            if not tpath.startswith("/usr/bin/"):
                errors.append(f"Tool '{tname}' resolved outside /usr/bin: {tpath!r}")
        elif line.startswith("DSO:"):
            parts = line.split(":", 2)
            tname, dline = parts[1], parts[2].strip()
            if "x86_64-linux-gnu" in dline or "/tools/" in dline or "not found" in dline:
                dso_leaks.setdefault(tname, []).append(dline)
    if dso_leaks:
        errors.append(f"Host/tools DSO leakage detected: {dso_leaks}")

    stray_mounts = [line for line in host_mounts_after.splitlines() if lfs_root in line]
    if stray_mounts:
        errors.append(f"Mounts remained attached under {lfs_root} after chroot exit: {stray_mounts}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "uid_map": uid_map,
        "gid_map": gid_map,
        "nspid": sections.get("NSPID", []),
        "vfs": vfs_kv,
        "tools_resolved": tools_resolved,
        "dso_leaks": dso_leaks,
        "stray_mounts": stray_mounts,
        "path": path_val,
    }


def verify_chroot_env(workspace: Path, *, repo_root: Path | None = None) -> ToolchainVerifyReport:
    """Verify rootless podman-unshare chroot namespace isolation, VFS mounts, and teardown."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    effective_repo = (repo_root or _find_repo_root()).resolve()
    recipes_dir = effective_repo / "bootstrap" / "recipes" / "stage2"
    artifacts_dir = ws / "artifacts" / "stage2"
    logs_dir = ws / "logs" / "stage2"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "verify-chroot-env.log"
    checks: list[CheckResult] = []
    analysis: dict[str, Any] = {}

    if not (lfs_root / "etc" / "passwd").is_file() and (recipes_dir / "00-init-chroot-fhs.sh").is_file():
        init_dir = ws / "build" / "stage2" / "_fhs-init"
        init_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            build_chroot_command(ws, recipes_dir, init_dir, "00-init-chroot-fhs.sh", "install", DEFAULT_CHROOT_JOBS),
            check=False,
        )
        _host_unshare_rm_tree(init_dir)

    probe_dir = ws / "build" / "stage2" / "_chroot-probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    probe_runner = probe_dir / "run_probe.sh"
    probe_runner.write_text(_CHROOT_ENV_PROBE_SH, encoding="utf-8", newline="\n")

    cmd = [
        "podman",
        "unshare",
        "unshare",
        "--mount",
        "--pid",
        "--fork",
        "bash",
        "-c",
        _CHROOT_ENTER_SCRIPT,
        "furrbyte-chroot-probe",
        str(lfs_root),
        str(ws / "sources"),
        str(probe_dir.resolve()),
        str(recipes_dir.resolve()),
        "1",
        "/build/run_probe.sh",
        "post",
    ]
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
    _host_unshare_rm_tree(probe_dir)
    host_mounts_after = Path("/proc/mounts").read_text(encoding="utf-8", errors="replace") if Path("/proc/mounts").is_file() else ""

    if proc.returncode != 0:
        checks.append(
            CheckResult(
                "chroot-probe-exec",
                CheckStatus.FAIL,
                f"Chroot probe exited {proc.returncode}: stdout={proc.stdout[-500:]!r} stderr={proc.stderr.strip()}",
            )
        )
    else:
        analysis = parse_chroot_probe_output(
            proc.stdout, host_uid=os.geteuid(), host_mounts_after=host_mounts_after, lfs_root=str(lfs_root)
        )
        err_text = "\n".join(analysis["errors"])
        checks.append(
            CheckResult(
                "chroot-uid-gid-mapping",
                CheckStatus.PASS if ("UID/GID" not in err_text and "uid_map" not in err_text and "UID 0" not in err_text) else CheckStatus.FAIL,
                f"host_uid={os.geteuid()}, uid_map={analysis['uid_map']!r}, nspid={analysis['nspid']}",
            )
        )
        checks.append(
            CheckResult(
                "chroot-fs-isolation",
                CheckStatus.PASS if ("Host filesystem" not in err_text and "read-only" not in err_text) else CheckStatus.FAIL,
                "Host Debian/user paths hidden inside chroot, /sources read-only enforced",
            )
        )
        checks.append(
            CheckResult(
                "chroot-vfs-pts-tmp",
                CheckStatus.PASS if ("PTY" not in err_text and "Character device" not in err_text and "Virtual/temp" not in err_text) else CheckStatus.FAIL,
                f"VFS checks: {analysis['vfs']}",
            )
        )
        checks.append(
            CheckResult(
                "chroot-no-host-tool-leak",
                CheckStatus.PASS if ("Tool " not in err_text and "DSO leakage" not in err_text and "Controlled chroot" not in err_text) else CheckStatus.FAIL,
                f"PATH={analysis['path']}, tools={analysis['tools_resolved']}",
            )
        )
        checks.append(
            CheckResult(
                "chroot-mount-teardown",
                CheckStatus.PASS if not analysis["stray_mounts"] else CheckStatus.FAIL,
                "Zero stray mounts under target rootfs after chroot exit" if not analysis["stray_mounts"] else f"Stray mounts: {analysis['stray_mounts']}",
            )
        )
        if not analysis["valid"]:
            checks.append(CheckResult("chroot-aggregate-validation", CheckStatus.FAIL, "; ".join(analysis["errors"])))

    summary = {s.value: 0 for s in CheckStatus}
    for c in checks:
        summary[c.status.value] += 1
    passed = summary[CheckStatus.FAIL.value] == 0
    report = ToolchainVerifyReport(
        passed=passed,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(lfs_root / "tools"),
        target_triplet=TARGET_TRIPLET,
        checks=checks,
        summary=summary,
        artifacts={"analysis": analysis},
        log_path=str(log_path),
    )
    log_path.write_text(
        "\n".join(
            [
                f"Furrbyte Rootless Chroot Env Verification ({datetime.now(timezone.utc).isoformat()})",
                f"Status: {'PASS' if passed else 'FAIL'}",
                *[f"  [{c.status.value:4s}] {c.id}: {c.summary}" for c in checks],
                f"Summary: {summary}",
            ]
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (artifacts_dir / "verify-chroot-env.json").write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


_NATIVE_COMPILER_PROBE_SH = r"""#!/usr/bin/env bash
set -euo pipefail
echo "PATH=$PATH"
echo "TOOLS_EXISTS=$([ -e /tools ] && echo 1 || echo 0)"
for t in gcc g++ cc c++ as ld readelf; do
  echo "PROG:${t}=$(command -v "$t" 2>/dev/null || true)"
done

cat > /build/native_c.c << 'EOF'
#include <stdio.h>
int main(void) {
  printf("furrbyte-native-c-ok\n");
  return 0;
}
EOF

cat > /build/native_cpp.cpp << 'EOF'
#include <algorithm>
#include <iostream>
#include <string>
#include <vector>
int main() {
  std::vector<int> v{3, 1, 2};
  std::sort(v.begin(), v.end());
  if (v[0] == 1 && v[2] == 3) {
    std::cout << "furrbyte-native-cpp-ok\n";
    return 0;
  }
  return 1;
}
EOF

cat > /build/native_exc.cpp << 'EOF'
#include <iostream>
#include <stdexcept>
void boom() { throw std::runtime_error("furrbyte-native-exc-ok"); }
int main() {
  try {
    boom();
  } catch (const std::exception &e) {
    std::cout << e.what() << "\n";
    return 0;
  }
  return 1;
}
EOF

cat > /build/native_pthread.cpp << 'EOF'
#include <iostream>
#include <pthread.h>
pthread_mutex_t mtx = PTHREAD_MUTEX_INITIALIZER;
long counter = 0;
void *worker(void *) {
  for (int i = 0; i < 10000; i++) {
    pthread_mutex_lock(&mtx);
    counter++;
    pthread_mutex_unlock(&mtx);
  }
  return nullptr;
}
int main() {
  pthread_t t[4];
  for (int i = 0; i < 4; i++) pthread_create(&t[i], nullptr, worker, nullptr);
  for (int i = 0; i < 4; i++) pthread_join(t[i], nullptr);
  std::cout << "furrbyte-native-pthread-ok threads=4 sum=" << counter << "\n";
  return counter == 40000 ? 0 : 1;
}
EOF

run_case() {
  local name="$1"
  local compiler="$2"
  local extra="$3"
  local src="$4"
  local bin="/build/bin_${name}"
  local vlog="/build/${name}.verbose.log"
  echo "===CASE:${name}==="
  set +e
  $compiler -v -Wl,--verbose $extra "$src" -o "$bin" >"$vlog" 2>&1
  local crc=$?
  set -e
  echo "COMPILE_RC=${crc}"
  if [ "$crc" -eq 0 ] && [ -x "$bin" ]; then
    set +e
    local out
    out="$("$bin" 2>&1)"
    local rrc=$?
    set -e
    echo "RUN_RC=${rrc}"
    echo "STDOUT=${out}"
    echo "---DSOS---"
    /usr/lib/ld-linux-x86-64.so.2 --inhibit-cache --library-path /usr/lib --list "$bin" 2>&1 || true
    echo "---VLOG_START---"
    cat "$vlog"
    echo "---VLOG_END---"
  else
    echo "---VLOG_START---"
    cat "$vlog"
    echo "---VLOG_END---"
  fi
}

run_case c /usr/bin/gcc "" /build/native_c.c
run_case cpp /usr/bin/g++ "" /build/native_cpp.cpp
run_case exceptions /usr/bin/g++ "" /build/native_exc.cpp
run_case pthread /usr/bin/g++ "-pthread" /build/native_pthread.cpp
echo "NATIVE_COMPILER_PROBE_DONE=1"
"""


def parse_native_compiler_output(stdout: str) -> dict[str, Any]:
    """Parse verbose compiler, assembler, linker, CRT, and runtime traces from `_NATIVE_COMPILER_PROBE_SH`."""
    lines = stdout.splitlines()
    progs: dict[str, str] = {}
    path_val = ""
    tools_exists = True
    cases: dict[str, dict[str, Any]] = {}
    cur_case: str | None = None
    in_dsos = False
    in_vlog = False
    done = False

    for line in lines:
        if cur_case is None:
            if line.startswith("PATH="):
                path_val = line[5:].strip()
            elif line.startswith("TOOLS_EXISTS="):
                tools_exists = line[13:].strip() == "1"
            elif line.startswith("PROG:"):
                k, v = line[5:].split("=", 1)
                progs[k] = v.strip()
        if line.startswith("===CASE:") and line.endswith("==="):
            cur_case = line[8:-3]
            cases[cur_case] = {"compile_rc": -1, "run_rc": -1, "stdout": "", "dsos": [], "vlog_lines": []}
            in_dsos = False
            in_vlog = False
            continue
        if line == "NATIVE_COMPILER_PROBE_DONE=1":
            done = True
            cur_case = None
            continue
        if cur_case is None:
            continue
        c = cases[cur_case]
        if line == "---DSOS---":
            in_dsos = True
            in_vlog = False
            continue
        if line == "---VLOG_START---":
            in_dsos = False
            in_vlog = True
            continue
        if line == "---VLOG_END---":
            in_vlog = False
            continue
        if in_dsos:
            if line.strip():
                c["dsos"].append(line.strip())
        elif in_vlog:
            c["vlog_lines"].append(line)
        elif line.startswith("COMPILE_RC="):
            c["compile_rc"] = int(line.split("=", 1)[1])
        elif line.startswith("RUN_RC="):
            c["run_rc"] = int(line.split("=", 1)[1])
        elif line.startswith("STDOUT="):
            c["stdout"] = line.split("=", 1)[1]

    expected_map = {
        "c": "furrbyte-native-c-ok",
        "cpp": "furrbyte-native-cpp-ok",
        "exceptions": "furrbyte-native-exc-ok",
        "pthread": "furrbyte-native-pthread-ok threads=4 sum=40000",
    }
    errors: list[str] = []
    if not done:
        errors.append("Native compiler probe did not reach completion marker.")
    if path_val != "/usr/bin:/usr/sbin" or "/tools" in path_val:
        errors.append(f"Unexpected chroot PATH during native compiler check: {path_val!r}")
    for key in ("gcc", "g++", "as", "ld"):
        if not progs.get(key, "").startswith("/usr/bin/"):
            errors.append(f"Compiler tool '{key}' resolved outside /usr/bin: {progs.get(key)!r}")

    for cname, expected in expected_map.items():
        c = cases.get(cname)
        if not c:
            errors.append(f"Missing probe result for '{cname}'.")
            continue
        vlog = "\n".join(c["vlog_lines"])
        c["verbose_log_text"] = vlog
        c["cc1_lines"] = [l.strip() for l in c["vlog_lines"] if ("cc1 " in l or "cc1plus " in l)]
        c["as_lines"] = [l.strip() for l in c["vlog_lines"] if ("/as " in l or " as " in l)]
        c["ld_lines"] = [l.strip() for l in c["vlog_lines"] if "collect2" in l]
        c["crt_objects"] = re.findall(r"attempt to open (/\S+\.o) succeeded", vlog)
        inc_dirs: list[str] = []
        in_inc = False
        for l in c["vlog_lines"]:
            if l.strip() == "#include <...> search starts here:":
                in_inc = True
                continue
            if in_inc:
                if l.strip() == "End of search list.":
                    in_inc = False
                else:
                    inc_dirs.append(l.strip())
        c["include_dirs"] = inc_dirs
        c.pop("vlog_lines", None)

        c["matched"] = c["compile_rc"] == 0 and c["run_rc"] == 0 and expected in c["stdout"]
        if not c["matched"]:
            errors.append(f"Native compiler test '{cname}' failed (compile_rc={c['compile_rc']}, run_rc={c['run_rc']}, stdout={c['stdout']!r}).")
        evidence_blob = "\n".join([*c["cc1_lines"], *c["as_lines"], *c["crt_objects"], *c["include_dirs"], *c["dsos"]])
        if "/tools" in evidence_blob or "x86_64-linux-gnu" in evidence_blob or "not found" in evidence_blob:
            errors.append(f"Native compiler '{cname}' referenced forbidden /tools or host path: {evidence_blob}")
        if not any("/usr/lib/" in o for o in c["crt_objects"]):
            errors.append(f"Native compiler '{cname}' missing /usr/lib CRT startup objects: {c['crt_objects']}")

    return {"valid": len(errors) == 0, "errors": errors, "path": path_val, "progs": progs, "tools_dir_exists": tools_exists, "cases": cases}


def verify_native_compiler(
    workspace: Path,
    *,
    stage_label: str = "stage2",
    repo_root: Path | None = None,
) -> ToolchainVerifyReport:
    """Compile and run real C, C++, exception, and -pthread tests with native `/usr/bin/gcc`/`g++` inside chroot."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    effective_repo = (repo_root or _find_repo_root()).resolve()
    recipes_dir = effective_repo / "bootstrap" / "recipes" / "stage2"
    artifacts_dir = ws / "artifacts" / stage_label
    nc_dir = artifacts_dir / "native-compiler"
    logs_dir = ws / "logs" / stage_label
    nc_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "verify-native-compiler.log"
    checks: list[CheckResult] = []
    parsed: dict[str, Any] = {}

    probe_dir = ws / "build" / stage_label / "_native-compiler-probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    (probe_dir / "run_probe.sh").write_text(_NATIVE_COMPILER_PROBE_SH, encoding="utf-8", newline="\n")

    cmd = [
        "podman",
        "unshare",
        "unshare",
        "--mount",
        "--pid",
        "--fork",
        "bash",
        "-c",
        _CHROOT_ENTER_SCRIPT,
        "furrbyte-native-cc-probe",
        str(lfs_root),
        str(ws / "sources"),
        str(probe_dir.resolve()),
        str(recipes_dir.resolve()),
        "1",
        "/build/run_probe.sh",
        "post",
    ]
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
    _host_unshare_rm_tree(probe_dir)

    if proc.returncode != 0:
        checks.append(
            CheckResult(
                "native-compiler-probe",
                CheckStatus.FAIL,
                f"Native compiler probe exited {proc.returncode}: stdout={proc.stdout[-500:]!r} stderr={proc.stderr.strip()}",
            )
        )
    else:
        parsed = parse_native_compiler_output(proc.stdout)
        progs = parsed["progs"]
        checks.append(
            CheckResult(
                "native-toolchain-paths",
                CheckStatus.PASS if all(progs.get(k, "").startswith("/usr/bin/") for k in ("gcc", "g++", "as", "ld")) else CheckStatus.FAIL,
                f"PATH={parsed['path']}, tools_dir_exists={parsed['tools_dir_exists']}, progs={progs}",
            )
        )
        cases = parsed["cases"]
        for cname in ("c", "cpp", "exceptions", "pthread"):
            c = cases.get(cname, {})
            vpath = nc_dir / f"{cname}.verbose.log"
            vtext = c.pop("verbose_log_text", "")
            if vtext:
                vpath.write_text(vtext, encoding="utf-8", newline="\n")
                c["verbose_log_file"] = str(vpath)
            no_leak = "/tools" not in json.dumps(c) and "x86_64-linux-gnu" not in json.dumps(c)
            ok = bool(c.get("matched")) and no_leak
            checks.append(
                CheckResult(
                    f"native-{cname}",
                    CheckStatus.PASS if ok else CheckStatus.FAIL,
                    f"stdout={c.get('stdout')!r}, crt_count={len(c.get('crt_objects', []))}, dsos={c.get('dsos')}, verbose_log={vpath}",
                    {
                        "cc1": c.get("cc1_lines"),
                        "as": c.get("as_lines"),
                        "ld": c.get("ld_lines"),
                        "crt_objects": c.get("crt_objects"),
                        "include_dirs": c.get("include_dirs"),
                        "dsos": c.get("dsos"),
                    },
                )
            )
        if not parsed["valid"]:
            checks.append(CheckResult("native-compiler-isolation", CheckStatus.FAIL, "; ".join(parsed["errors"])))

    summary = {s.value: 0 for s in CheckStatus}
    for c in checks:
        summary[c.status.value] += 1
    passed = summary[CheckStatus.FAIL.value] == 0
    report = ToolchainVerifyReport(
        passed=passed,
        workspace=str(ws),
        lfs_root=str(lfs_root),
        tools_root=str(lfs_root / "tools"),
        target_triplet=TARGET_TRIPLET,
        checks=checks,
        summary=summary,
        artifacts={"stage_label": stage_label, "probe": parsed},
        log_path=str(log_path),
    )
    log_path.write_text(
        "\n".join(
            [
                f"Furrbyte Native Target Compiler Verification ({stage_label}) ({datetime.now(timezone.utc).isoformat()})",
                f"Status: {'PASS' if passed else 'FAIL'}",
                *[f"  [{c.status.value:4s}] {c.id}: {c.summary}" for c in checks],
                f"Summary: {summary}",
            ]
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (artifacts_dir / "verify-native-compiler.json").write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


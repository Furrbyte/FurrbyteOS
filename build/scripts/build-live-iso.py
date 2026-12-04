#!/usr/bin/env python3
"""Furrbyte Linux M9 UEFI Live ISO Builder (SquashFS+Zstd + OverlayFS + Recovery + Signed .fur Installer Pool).

Never includes private signing keys, development secrets, or build-host machine-id.
Supports deterministic timestamps via --source-date-epoch for reproducible ISO builds.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from package_versions import latest_archives
except ImportError:  # pragma: no cover - fallback when imported by path in tests
    from build.scripts.package_versions import latest_archives  # type: ignore[no-redef]

PUBLIC_CERT_STORE_PREFIXES = (
    "etc/ssl/certs",
    "usr/share/ca-certificates",
    "usr/lib/ssl",
    "etc/ca-certificates",
)

PRIVATE_KEY_GLOBS = (
    "*.key",
    "*.priv",
    "*.sec",
    "ssh_host_*_key",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd: list[str], *, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, text=True, check=check)


def _is_under_public_cert_store(rel_posix: str) -> bool:
    norm = rel_posix.lstrip("/")
    return any(norm == p or norm.startswith(p + "/") for p in PUBLIC_CERT_STORE_PREFIXES)


def _is_public_cert_only_pem(path: Path) -> bool:
    """Return True only if a .pem file contains public certificate blocks and zero private-key markers."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if b"PRIVATE KEY" in data:
        return False
    return b"-----BEGIN CERTIFICATE-----" in data or b"-----BEGIN TRUSTED CERTIFICATE-----" in data


def scan_live_rootfs_private_keys(live_root: Path) -> list[str]:
    """Scan the entire staged live rootfs for private key files, excluding public CA cert stores."""
    found: list[str] = []
    for dp, dns, fns in os.walk(live_root, followlinks=False):
        rel_dp = Path(dp).relative_to(live_root).as_posix()
        if rel_dp == ".":
            rel_dp = ""
        # Prune public cert stores and virtual mountpoints
        pruned: list[str] = []
        for d in sorted(dns):
            rel_d = f"{rel_dp}/{d}" if rel_dp else d
            if rel_d in ("proc", "sys", "dev") or _is_under_public_cert_store(rel_d):
                continue
            pruned.append(d)
        dns[:] = pruned
        for fn in sorted(fns):
            full = Path(dp) / fn
            if full.is_symlink():
                continue
            rel_f = f"{rel_dp}/{fn}" if rel_dp else fn
            if _is_under_public_cert_store(rel_f):
                continue
            if any(fnmatch.fnmatch(fn, pat) for pat in PRIVATE_KEY_GLOBS):
                found.append(rel_f)
            elif fnmatch.fnmatch(fn, "*.pem"):
                if not _is_public_cert_only_pem(full):
                    found.append(rel_f)
    return found


def is_machine_id_sanitized(live_root: Path) -> bool:
    """Return True iff etc/machine-id is absent, empty, or 'uninitialized'."""
    mid = live_root / "etc" / "machine-id"
    if not mid.exists() and not mid.is_symlink():
        return True
    if mid.is_symlink():
        return False
    content = mid.read_bytes().strip()
    return content in (b"", b"uninitialized")


def compute_live_build_id(epoch: int, kernel_rel: str, sqfs_sha256: str, package_names: list[str]) -> str:
    """Compute a deterministic Live ISO build ID embedded as /.furrbyte-build-id."""
    h = hashlib.sha256()
    h.update(f"epoch={epoch}\nkernel={kernel_rel}\nsqfs={sqfs_sha256}\n".encode("utf-8"))
    for name in sorted(package_names):
        h.update(f"pkg={name}\n".encode("utf-8"))
    return h.hexdigest()[:32]


def verify_no_private_keys(live_root: Path) -> list[str]:
    """Scan entire live rootfs (under podman unshare when needed on Linux) and return any private key paths."""
    if platform.system() == "Linux" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("podman"):
        helper = (
            "import fnmatch, json, os, sys; from pathlib import Path\n"
            f"CERT_PREFIXES = {PUBLIC_CERT_STORE_PREFIXES!r}\n"
            f"KEY_GLOBS = {PRIVATE_KEY_GLOBS!r}\n"
            "root = Path(sys.argv[1])\n"
            "def is_cert_dir(r): return any(r == p or r.startswith(p + '/') for p in CERT_PREFIXES)\n"
            "found = []\n"
            "for dp, dns, fns in os.walk(root, followlinks=False):\n"
            "  rel_dp = Path(dp).relative_to(root).as_posix()\n"
            "  if rel_dp == '.': rel_dp = ''\n"
            "  dns[:] = [d for d in sorted(dns) if (f'{rel_dp}/{d}' if rel_dp else d) not in ('proc','sys','dev') and not is_cert_dir(f'{rel_dp}/{d}' if rel_dp else d)]\n"
            "  for fn in sorted(fns):\n"
            "    full = Path(dp) / fn\n"
            "    if full.is_symlink(): continue\n"
            "    rel_f = f'{rel_dp}/{fn}' if rel_dp else fn\n"
            "    if is_cert_dir(rel_f): continue\n"
            "    if any(fnmatch.fnmatch(fn, g) for g in KEY_GLOBS):\n"
            "      found.append(rel_f)\n"
            "    elif fnmatch.fnmatch(fn, '*.pem'):\n"
            "      data = full.read_bytes()\n"
            "      if b'PRIVATE KEY' in data or (b'-----BEGIN CERTIFICATE-----' not in data and b'-----BEGIN TRUSTED CERTIFICATE-----' not in data):\n"
            "        found.append(rel_f)\n"
            "sys.stdout.write(json.dumps(found))\n"
        )
        proc = subprocess.run(
            ["podman", "unshare", sys.executable, "-c", helper, str(live_root)],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        return list(json.loads(proc.stdout))
    return scan_live_rootfs_private_keys(live_root)


def check_machine_id_sanitized(live_root: Path) -> bool:
    """Verify etc/machine-id is sanitized (using podman unshare on Linux when non-root)."""
    if platform.system() == "Linux" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("podman"):
        helper = (
            "import sys; from pathlib import Path\n"
            "mid = Path(sys.argv[1]) / 'etc' / 'machine-id'\n"
            "ok = (not mid.exists() and not mid.is_symlink()) or (not mid.is_symlink() and mid.read_bytes().strip() in (b'', b'uninitialized'))\n"
            "sys.stdout.write('1' if ok else '0')\n"
        )
        proc = subprocess.run(
            ["podman", "unshare", sys.executable, "-c", helper, str(live_root)],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        return proc.stdout.strip() == "1"
    return is_machine_id_sanitized(live_root)


def discover_kernel_release(boot_dir: Path) -> str:
    candidates: list[str] = []
    for p in boot_dir.iterdir():
        if p.is_symlink() or not p.is_file():
            continue
        if p.name.startswith("vmlinuz-"):
            rel = p.name.removeprefix("vmlinuz-")
            if rel and rel != "furrbyte":
                candidates.append(rel)
    if not candidates:
        raise FileNotFoundError(f"Missing kernel image under {boot_dir}")

    def sort_key(rel: str) -> tuple[list[int], str]:
        nums: list[int] = []
        for part in rel.replace("-", ".").replace("_", ".").split("."):
            if part.isdigit():
                nums.append(int(part))
            else:
                break
        return nums, rel

    return max(candidates, key=sort_key)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build bootable UEFI Furrbyte Linux Live ISO.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--rootfs", type=Path, required=True, help="Clean packaged Furrbyte rootfs directory.")
    ap.add_argument("--packages-dir", type=Path, action="append", required=True, help="Directories containing signed .fur packages to embed on ISO.")
    ap.add_argument("--installer-bin", type=Path, required=True, help="Compiled Furrbyte furrbyte-installer binary.")
    ap.add_argument("--initramfs", type=Path, required=True, help="Unified Furrbyte initramfs image.")
    ap.add_argument("--xorriso", type=Path, required=True, help="Path to xorriso binary.")
    ap.add_argument("--output", type=Path, required=True, help="Output .iso path.")
    ap.add_argument("--kernel-rel", type=str, default="auto", help="Kernel release or 'auto' to discover vmlinuz-*.")
    ap.add_argument("--source-date-epoch", type=int, default=1700000000, help="Deterministic epoch for ISO timestamps.")
    args = ap.parse_args()

    epoch = int(args.source_date_epoch)
    iso_mod_date = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S00")
    ws = args.workspace.resolve()
    rootfs = args.rootfs.resolve()
    out_iso = args.output.resolve()
    out_iso.parent.mkdir(parents=True, exist_ok=True)

    stage = ws / "build" / "m9-iso-stage"
    live_root = stage / "live-rootfs"
    iso_tree = stage / "iso-tree"
    subprocess.run(["podman", "unshare", "rm", "-rf", str(stage)], check=True)
    iso_tree.mkdir(parents=True, exist_ok=True)
    (iso_tree / "live").mkdir(parents=True, exist_ok=True)
    (iso_tree / "boot" / "grub").mkdir(parents=True, exist_ok=True)
    (iso_tree / "packages").mkdir(parents=True, exist_ok=True)

    print(f"[M9] Preparing sanitized live rootfs copy from {rootfs}...", flush=True)
    subprocess.run(
        [
            "podman",
            "unshare",
            "bash",
            "-euo",
            "pipefail",
            "-c",
            f"""
            ROOT={shlex.quote(str(live_root))}
            cp -a {shlex.quote(str(rootfs))} "$ROOT"
            install -Dm0755 {shlex.quote(str(args.installer_bin.resolve()))} "$ROOT/usr/bin/furrbyte-installer"
            if chroot "$ROOT" /usr/bin/getent group wheel >/dev/null 2>&1 && \
               chroot "$ROOT" /usr/bin/getent passwd furuser >/dev/null 2>&1; then
              chroot "$ROOT" /usr/sbin/usermod -aG wheel furuser || true
            fi
            # Expose installer shortcut directly on Live Desktop
            if [ -f "$ROOT/usr/share/applications/org.furrbyte.installer.desktop" ]; then
              install -d -m 0755 "$ROOT/home/furuser/Desktop"
              install -m 0755 "$ROOT/usr/share/applications/org.furrbyte.installer.desktop" "$ROOT/home/furuser/Desktop/Install-Furrbyte-Linux.desktop"
              chown -R 1000:1000 "$ROOT/home/furuser/Desktop"
            fi
            # Live-ISO-only UX overrides (never packaged in .fur, so installed OS enforces SDDM login & Polkit admin auth)
            install -d -m 0755 "$ROOT/etc/sddm.conf.d"
            printf '%s\\n' \
              '[Autologin]' \
              'User=furuser' \
              'Session=plasma.desktop' \
              'Relogin=false' \
              > "$ROOT/etc/sddm.conf.d/20-furrbyte-live-autologin.conf"
            chmod 0644 "$ROOT/etc/sddm.conf.d/20-furrbyte-live-autologin.conf"
            install -d -m 0755 "$ROOT/home/furuser/.config"
            printf '%s\\n' \
              '[Daemon]' \
              'Autolock=false' \
              'LockOnResume=false' \
              > "$ROOT/home/furuser/.config/kscreenlockerrc"
            chmod 0644 "$ROOT/home/furuser/.config/kscreenlockerrc"
            chown -R 1000:1000 "$ROOT/home/furuser/.config"
            install -d -m 0755 "$ROOT/etc/polkit-1/rules.d"
            chmod 0755 "$ROOT/etc/polkit-1/rules.d"
            printf '%s\\n' \
              '// Furrbyte Linux Live ISO ONLY (never installed to target OS)' \
              'polkit.addRule(function(action, subject) {{' \
              '    if (["org.furrbyte.installer.install", "org.furrbyte.pkg.manage", "org.furrbyte.pkg.list"].indexOf(action.id) >= 0 && subject.user == "furuser" && subject.isInGroup("wheel")) {{' \
              '        return polkit.Result.YES;' \
              '    }}' \
              '}});' \
              > "$ROOT/etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules"
            chmod 0644 "$ROOT/etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules"
            # Sanitize identity, live fstab (OverlayFS root), & ensure ZERO private keys leak into the Live ISO
            : > "$ROOT/etc/machine-id"
            printf '# Furrbyte Linux Live ISO (OverlayFS root)\\n' > "$ROOT/etc/fstab"
            rm -rf "$ROOT/var/log/journal"/* "$ROOT/tmp"/* "$ROOT/var/tmp"/* "$ROOT/root/.bash_history" "$ROOT/home/furuser/.bash_history"
            for p in etc/machine-id etc/fstab etc/group etc/gshadow etc/group- etc/gshadow- etc/sddm.conf.d etc/sddm.conf.d/20-furrbyte-live-autologin.conf etc/polkit-1/rules.d etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules usr/bin/furrbyte-installer home/furuser/.config home/furuser/.config/kscreenlockerrc home/furuser/Desktop home/furuser/Desktop/Install-Furrbyte-Linux.desktop; do
              [ -e "$ROOT/$p" ] && touch -h -d '@{epoch}' "$ROOT/$p" || true
            done
            """,
        ],
        check=True,
    )

    found_private_keys = verify_no_private_keys(live_root)
    private_keys_present = bool(found_private_keys)
    if private_keys_present:
        raise RuntimeError(f"Private key(s) found in staged Live ISO: {found_private_keys[:10]}")
    sanitized_machine_id = check_machine_id_sanitized(live_root)
    if not sanitized_machine_id:
        raise RuntimeError("Non-empty /etc/machine-id found in staged Live ISO")
    installer_sha256 = sha256_file(args.installer_bin.resolve())

    kernel_rel = (
        discover_kernel_release(live_root / "boot")
        if args.kernel_rel == "auto"
        else args.kernel_rel
    )
    vmlinuz = live_root / "boot" / f"vmlinuz-{kernel_rel}"
    if not vmlinuz.is_file():
        raise FileNotFoundError(f"Missing kernel image: {vmlinuz}")
    shutil.copy2(vmlinuz, iso_tree / "live" / "vmlinuz")
    shutil.copy2(args.initramfs.resolve(), iso_tree / "live" / "initramfs.img")

    # Collect latest signed .fur per package name (avoiding duplicate versions of the same package)
    latest_by_pkg = latest_archives(
        fp for pdir in args.packages_dir for fp in sorted(pdir.resolve().glob("*.fur"))
    )

    for _pkg_name, fp in sorted(latest_by_pkg.items()):
        shutil.copy2(fp, iso_tree / "packages" / fp.name)
    print(f"[M9] Embedded {len(latest_by_pkg)} signed .fur packages onto ISO /packages/ (kernel={kernel_rel}).", flush=True)

    # Build deterministic SquashFS+Zstd using Furrbyte's native mksquashfs inside target loader
    mksquashfs = rootfs / "usr/bin/mksquashfs"
    ld_linux = rootfs / "usr/lib/ld-linux-x86-64.so.2"
    ld_path = rootfs / "usr/lib"
    sqfs_out = iso_tree / "live" / "filesystem.squashfs"
    print(f"[M9] Compressing deterministic SquashFS+Zstd -> {sqfs_out}...", flush=True)
    subprocess.run(
        [
            "podman",
            "unshare",
            str(ld_linux),
            "--inhibit-cache",
            "--library-path",
            str(ld_path),
            str(mksquashfs),
            str(live_root),
            str(sqfs_out),
            "-comp",
            "zstd",
            "-Xcompression-level",
            "6",
            "-mkfs-time",
            str(epoch),
            "-all-time",
            str(epoch),
            "-noappend",
            "-no-progress",
        ],
        check=True,
    )

    # Embed deterministic .furrbyte-build-id matching this exact Live ISO build so initramfs
    # can verify ISO identity on multi-ISO sticks (Issue #15).
    sqfs_sha = sha256_file(sqfs_out)
    build_id = compute_live_build_id(epoch, kernel_rel, sqfs_sha, [fp.name for fp in latest_by_pkg.values()])
    (iso_tree / ".furrbyte-build-id").write_text(build_id + "\n", encoding="utf-8", newline="\n")

    # Build GRUB UEFI config (Normal Live + Recovery / Rescue mode) and El Torito EFI boot image
    grub_cfg = iso_tree / "boot" / "grub" / "grub.cfg"
    grub_cfg.write_text(
        "set default=0\n"
        "set timeout=3\n"
        "if serial --unit=0 --speed=115200; then\n"
        "    terminal_input serial console\n"
        "    terminal_output serial console\n"
        "fi\n\n"
        'menuentry "Furrbyte Linux Live (UEFI)" {\n'
        "    search --no-floppy --label --set=root FURRBYTE_LIVE\n"
        '    echo "GRUB: Booting Furrbyte Linux Live ISO..."\n'
        f"    linux /live/vmlinuz furrbyte.live=1 furrbyte.build_id={build_id} console=ttyS0,115200n8 console=tty0 systemd.show_status=true lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1\n"
        "    initrd /live/initramfs.img\n"
        "}\n\n"
        'menuentry "Furrbyte Linux Recovery / Rescue Shell" {\n'
        "    search --no-floppy --label --set=root FURRBYTE_LIVE\n"
        '    echo "GRUB: Booting Furrbyte Linux Recovery Mode..."\n'
        f"    linux /live/vmlinuz furrbyte.live=1 furrbyte.build_id={build_id} systemd.unit=rescue.target console=ttyS0,115200n8 console=tty0 lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1\n"
        "    initrd /live/initramfs.img\n"
        "}\n",
        encoding="utf-8",
        newline="\n",
    )

    # Build standalone UEFI BOOTX64.EFI with SOURCE_DATE_EPOCH
    efi_boot_bin = stage / "BOOTX64.EFI"
    subprocess.run(
        [
            "podman",
            "unshare",
            "--",
            "unshare",
            "--mount",
            "bash",
            "-euo",
            "pipefail",
            "-c",
            f"""
            ROOT={shlex.quote(str(live_root))}
            export SOURCE_DATE_EPOCH='{epoch}'
            export TZ=UTC
            cp {shlex.quote(str(grub_cfg))} "$ROOT/tmp/live-grub.cfg"
            touch -d '@{epoch}' "$ROOT/tmp/live-grub.cfg"
            chroot "$ROOT" /usr/bin/env SOURCE_DATE_EPOCH='{epoch}' TZ=UTC /usr/bin/grub-mkstandalone \
              -O x86_64-efi \
              -o /tmp/BOOTX64.EFI \
              --modules="part_gpt part_msdos ext2 btrfs fat iso9660 search search_label search_fs_uuid linux normal serial terminal terminfo configfile echo all_video efi_gop" \
              "boot/grub/grub.cfg=/tmp/live-grub.cfg"
            cp "$ROOT/tmp/BOOTX64.EFI" {shlex.quote(str(efi_boot_bin))}
            touch -d '@{epoch}' {shlex.quote(str(efi_boot_bin))}
            rm -f "$ROOT/tmp/live-grub.cfg" "$ROOT/tmp/BOOTX64.EFI"
            """,
        ],
        check=True,
    )

    # Create deterministic FAT16 El Torito UEFI boot image (16 MiB)
    efiboot_img = iso_tree / "boot" / "efiboot.img"
    env_mt = {**os.environ, "MTOOLS_SKIP_CHECK": "1", "SOURCE_DATE_EPOCH": str(epoch), "TZ": "UTC"}
    run_cmd(["truncate", "-s", "16M", str(efiboot_img)])
    mkfs_inv = subprocess.run(
        ["mkfs.vfat", "--invariant", "-F", "16", "-i", "46555252", "-n", "EFIBOOT", str(efiboot_img)],
        env=env_mt,
        text=True,
        capture_output=True,
    )
    mkfs_inv.check_returncode()
    run_cmd(["mmd", "-i", str(efiboot_img), "::/EFI", "::/EFI/BOOT"], env=env_mt)
    run_cmd(["mcopy", "-m", "-i", str(efiboot_img), str(efi_boot_bin), "::/EFI/BOOT/BOOTX64.EFI"], env=env_mt)
    iso_efi_boot = iso_tree / "EFI" / "BOOT"
    iso_efi_boot.mkdir(parents=True, exist_ok=True)
    shutil.copy2(efi_boot_bin, iso_efi_boot / "BOOTX64.EFI")

    # Normalize every timestamp in iso_tree before xorriso
    run_cmd(["find", str(iso_tree), "-exec", "touch", "-h", "-d", f"@{epoch}", "{}", "+"])

    # Create UEFI-bootable ISO9660 via xorriso with fixed SOURCE_DATE_EPOCH and modification-date
    print(f"[M9] Creating deterministic UEFI Live ISO -> {out_iso}...", flush=True)
    run_cmd(
        [
            str(args.xorriso.resolve()),
            "-as",
            "mkisofs",
            "-iso-level",
            "3",
            "-r",
            "-full-iso9660-filenames",
            "-volid",
            "FURRBYTE_LIVE",
            "-eltorito-alt-boot",
            "-e",
            "boot/efiboot.img",
            "-no-emul-boot",
            "-isohybrid-gpt-basdat",
            "--modification-date=" + iso_mod_date,
            "-output",
            str(out_iso),
            str(iso_tree),
        ],
        env=env_mt,
    )

    iso_sha = sha256_file(out_iso)
    iso_size = out_iso.stat().st_size
    report = {
        "schema_version": 1,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_date_epoch": epoch,
        "build_id": build_id,
        "iso_path": str(out_iso),
        "iso_sha256": iso_sha,
        "iso_size_bytes": iso_size,
        "kernel_release": kernel_rel,
        "installer_sha256": installer_sha256,
        "embedded_packages_count": len(latest_by_pkg),
        "sanitized_machine_id": sanitized_machine_id,
        "private_keys_present": private_keys_present,
        "live_autologin": True,
    }
    report_path = out_iso.with_suffix(".json")
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    subprocess.run(["podman", "unshare", "rm", "-rf", str(stage)], check=True)
    print(f"BUILT_LIVE_ISO={out_iso} ({iso_size // (1024*1024)} MiB, sha256={iso_sha})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

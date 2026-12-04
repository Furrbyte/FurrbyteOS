#!/usr/bin/env python3
"""Furrbyte Linux Beta 1 Dual-Boot E2E QEMU Verification:
1. Create a 30 GiB virtual GPT disk simulating Windows 11 layout:
   - p1: 100 MiB FAT32 ESP with Windows bootmgfw.efi & BOOTX64.EFI markers
   - p2: 16 MiB Microsoft Reserved (MSR)
   - p3: 4 GiB Windows Basic Data partition with deterministic canary data + SHA-256
   - ~25 GiB unallocated free gap in the middle of the disk
   - p4: 512 MiB Windows Recovery partition at the end of the disk + SHA-256
2. Boot Live ISO via shared OVMF NVRAM, verify `inspect-disk` detects Windows + ESP + middle free gap,
   verify protected OS/Recovery partition rejection, and run `--mode alongside` install.
3. Verify zero damage to p1 Windows files, p3 Windows partition, and p4 Recovery partition, and verify
   GRUB includes `Windows Boot Manager` chainloader + NVRAM `Furrbyte Linux` entry.
4. Detach Live ISO completely, boot directly from NVRAM -> shared ESP -> /boot (ext4) -> LUKS2+Btrfs,
   unlock passphrase, and re-verify Windows partition/EFI hashes remain 100% unchanged!
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from verify_m8_m9_live_install import close_qemu, spawn_qemu  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Furrbyte Dual-Boot Alongside Windows in QEMU.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log-dir", type=Path, required=True)
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    ap.add_argument("--disk-gib", type=int, default=30)
    args = ap.parse_args()

    ws = args.workspace.resolve()
    iso_path = args.iso.resolve()
    args.log_dir.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)

    disk_bytes = args.disk_gib * 1024 * 1024 * 1024
    target_serial = "FURRBYTE-DUAL-01"
    luks_pass = "furrbyte-dualboot-pass"
    checks: list[dict[str, Any]] = []

    error_msg: str | None = None

    def write_report(passed: bool) -> None:
        report: dict[str, Any] = {
            "schema_version": 1,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "iso_path": str(iso_path),
            "passed": passed,
            "checks": checks,
        }
        if error_msg:
            report["error"] = error_msg
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    def record(cid: str, ok: bool, summary: str) -> None:
        checks.append({"id": cid, "status": "PASS" if ok else "FAIL", "summary": summary})
        print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: {summary}", flush=True)
        if not ok:
            write_report(False)
            raise AssertionError(f"[{cid}] {summary}")

    passed = False
    p3_hash = ""
    p4_hash = ""
    try:
      with tempfile.TemporaryDirectory(prefix="furrbyte-dualboot-", dir=str(ws / "tmp")) as tmp_str:
        tmp = Path(tmp_str)
        vars_shared = tmp / "OVMF_VARS_dualboot.fd"
        shutil.copy2(args.ovmf_vars, vars_shared)

        qemu_img = shutil.which("qemu-img")
        if qemu_img:
            target_disk = tmp / "furrbyte-dualboot.qcow2"
            subprocess.run([qemu_img, "create", "-q", "-f", "qcow2", str(target_disk), f"{args.disk_gib}G"], check=True)
            disk_fmt = "qcow2"
        else:
            target_disk = tmp / "furrbyte-dualboot.img"
            subprocess.run(["truncate", "-s", f"{args.disk_gib}G", str(target_disk)], check=True)
            disk_fmt = "raw"

        # --- PHASE 1: Live ISO -> Create Windows 11 GPT layout -> Inspect -> Safe Alongside Install ---
        live_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "8",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_shared}",
            "-drive", f"id=cd0,if=none,media=cdrom,readonly=on,file={iso_path}",
            "-device", "ide-cd,drive=cd0,bootindex=1",
            "-drive", f"id=tgt0,if=none,format={disk_fmt},file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=2",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
        ]
        proc, sess = spawn_qemu(live_cmd, args.log_dir / "phase1-dualboot-install.log")
        try:
            sess.read_until("furrbyte login:", timeout=180.0)
            sess.send_line("root")
            sess.read_until("Password:", timeout=20.0)
            sess.send_line("furrbyte-root")
            sess.read_until("# ", timeout=20.0)

            rc_mount, _ = sess.run_cmd(
                "(mountpoint -q /run/furrbyte-live || (mkdir -p /run/furrbyte-live && mount -o ro LABEL=FURRBYTE_LIVE /run/furrbyte-live))"
            )
            assert rc_mount == 0

            # Seed simulated Windows 11 GPT disk with 100M ESP, 16M MSR, 4G Windows C:, ~25G gap, 512M Recovery at end
            win_setup = (
                "cat <<'WINEOF' > /tmp/win_setup.sh\n"
                "#!/bin/bash\n"
                "set -euo pipefail\n"
                "TOTAL_SECTORS=$(blockdev --getsz /dev/vda)\n"
                "REC_START=$(( TOTAL_SECTORS - 1048576 - 2048 ))\n"
                "REC_START=$(( (REC_START / 2048) * 2048 ))\n"
                "sfdisk -q /dev/vda <<EOF\n"
                "label: gpt\n"
                "size=100M, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name=\"EFI system partition\"\n"
                "size=16M, type=E3C9E316-0B5C-4DB8-817D-F92DF00215AE, name=\"Microsoft reserved partition\"\n"
                "size=4G, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name=\"Basic data partition\"\n"
                "start=${REC_START}, size=1048576, type=DE94BBA4-06D1-4D40-A16A-BFD50179D6AC, name=\"Windows Recovery\"\n"
                "EOF\n"
                "udevadm settle\n"
                "mkfs.vfat -F 32 -n SYSTEM /dev/vda1 >/dev/null\n"
                "mkdir -p /tmp/wesp\n"
                "mount /dev/vda1 /tmp/wesp\n"
                "mkdir -p /tmp/wesp/EFI/Microsoft/Boot /tmp/wesp/EFI/BOOT\n"
                "printf 'WIN-BOOTMGFW-SENTINEL-BETA1' > /tmp/wesp/EFI/Microsoft/Boot/bootmgfw.efi\n"
                "printf 'WIN-FALLBACK-BOOTX64-SENTINEL' > /tmp/wesp/EFI/BOOT/BOOTX64.EFI\n"
                "sha256sum /tmp/wesp/EFI/Microsoft/Boot/bootmgfw.efi /tmp/wesp/EFI/BOOT/BOOTX64.EFI > /tmp/win-hashes.txt\n"
                "umount /tmp/wesp\n"
                "dd if=/dev/urandom bs=1M count=8 of=/dev/vda3 conv=fsync status=none\n"
                "P3_MB=$(( $(blockdev --getsize64 /dev/vda3) / 1048576 ))\n"
                "dd if=/dev/urandom bs=1M count=1 seek=$(( P3_MB - 1 )) of=/dev/vda3 conv=notrunc,fsync status=none\n"
                "dd if=/dev/urandom bs=1M count=8 of=/dev/vda4 conv=fsync status=none\n"
                "P4_MB=$(( $(blockdev --getsize64 /dev/vda4) / 1048576 ))\n"
                "dd if=/dev/urandom bs=1M count=1 seek=$(( P4_MB - 1 )) of=/dev/vda4 conv=notrunc,fsync status=none\n"
                "sha256sum /dev/vda3 | awk '{print \"P3_HASH=\" $1}' >> /tmp/win-hashes.txt\n"
                "sha256sum /dev/vda4 | awk '{print \"P4_HASH=\" $1}' >> /tmp/win-hashes.txt\n"
                "cat /tmp/win-hashes.txt\n"
                "echo WIN_LAYOUT_READY=1\n"
                "WINEOF\n"
                "bash /tmp/win_setup.sh"
            )
            rc_win, out_win = sess.run_cmd(win_setup, timeout=180.0)
            for line in out_win.splitlines():
                if line.startswith("P3_HASH="):
                    p3_hash = line.split("=", 1)[1].strip()
                elif line.startswith("P4_HASH="):
                    p4_hash = line.split("=", 1)[1].strip()
            record(
                "dualboot-simulated-windows-gpt-seeded",
                rc_win == 0 and "WIN_LAYOUT_READY=1" in out_win and len(p3_hash) == 64 and len(p4_hash) == 64,
                "Seeded simulated Windows 11 GPT disk (100M ESP + MSR + 4G C: + 25G middle gap + 512M WinRE) and hashed FULL p3 & p4 partitions",
            )

            rc_ins, out_ins = sess.run_cmd("furrbyte-installer inspect-disk --device /dev/vda")
            ins_ok = False
            if rc_ins == 0:
                try:
                    ins_doc = json.loads(out_ins[out_ins.find("{") : out_ins.rfind("}") + 1])
                    ins_ok = (
                        ins_doc.get("label") == "gpt"
                        and ins_doc.get("windows_detected") is True
                        and ins_doc.get("detected_esp") == "/dev/vda1"
                        and ins_doc.get("largest_free_bytes", 0) >= 20 * 1024 * 1024 * 1024
                        and any(p["path"] == "/dev/vda4" and p["is_protected_os"] for p in ins_doc.get("partitions", []))
                    )
                except Exception:
                    ins_ok = False
            record("dualboot-inspect-disk-detects-windows-esp-gap", ins_ok, "inspect-disk detected GPT, Windows, 100M ESP /dev/vda1, protected WinRE /dev/vda4, and >20 GiB free gap")

            # Unprivileged furuser inspect-disk + alongside plan check (matches GUI InstallerBridge running as furuser)
            rc_uins, out_uins = sess.run_cmd("su -s /bin/sh furuser -c 'furrbyte-installer inspect-disk --device /dev/vda'")
            uins_ok = False
            if rc_uins == 0:
                try:
                    uins_doc = json.loads(out_uins[out_uins.find("{") : out_uins.rfind("}") + 1])
                    uins_ok = (
                        uins_doc.get("label") == "gpt"
                        and uins_doc.get("windows_detected") is True
                        and uins_doc.get("detected_esp") == "/dev/vda1"
                        and len(uins_doc.get("partitions", [])) == 4
                        and uins_doc.get("largest_free_bytes", 0) >= 20 * 1024 * 1024 * 1024
                        and any(p["path"] == "/dev/vda4" and p["is_protected_os"] for p in uins_doc.get("partitions", []))
                    )
                except Exception:
                    uins_ok = False
            record("dualboot-unprivileged-furuser-inspect-disk", uins_ok, "Unprivileged furuser inspect-disk detected GPT, Windows, 100M ESP, 4 partitions, and >20 GiB free gap via lsblk/udev")

            secrets = json.dumps(dict(luks_passphrase=luks_pass, user_password="furrbyte", root_password="furrbyte-root"))
            rc, _ = sess.run_cmd(f"umask 077; printf '%s' '{secrets}' > /tmp/qa-install-secrets")
            assert rc == 0
            rc_uplan, _ = sess.run_cmd(
                f"su -s /bin/sh furuser -c \"furrbyte-installer plan --target-device /dev/vda --expect-serial {target_serial} "
                f"--expect-size-bytes {disk_bytes} --mode alongside --esp-partition /dev/vda1 "
                f"--passwords-json-stdin --packages-dir /run/furrbyte-live/packages --pubkey /etc/furpkg/dev-pkg.pub\" < /tmp/qa-install-secrets"
            )
            record("dualboot-unprivileged-furuser-plan-alongside", rc_uplan == 0, "Unprivileged furuser validated alongside dual-boot plan with zero root privileges")

            # Protected OS partition guard check
            for partition, kind in [("/dev/vda3", "windows-data"), ("/dev/vda4", "winre")]:
                rc_prot, out_prot = sess.run_cmd(
                    f"furrbyte-installer plan --target-device /dev/vda --expect-serial {target_serial} "
                    f"--expect-size-bytes {disk_bytes} --mode use-partition --esp-partition /dev/vda1 "
                    f"--root-partition {partition} --passwords-json-stdin < /tmp/qa-install-secrets "
                    f"--packages-dir /run/furrbyte-live/packages --pubkey /etc/furpkg/dev-pkg.pub"
                )
                record(f"dualboot-refuses-protected-{kind}-partition",
                       rc_prot != 0 and "protected OS" in out_prot,
                       f"Installer refused protected {kind} partition {partition}")

            # Safe Alongside installation into unallocated middle gap (using custom username `alex` to verify live `furuser` cleanup)
            rc_db, out_db = sess.run_cmd(
                f"furrbyte-installer install --mode alongside --esp-partition /dev/vda1 "
                f"--confirm-destructive-format --target-device /dev/vda --expect-serial {target_serial} "
                f"--expect-size-bytes {disk_bytes} --hostname furrbyte-dual --username alex "
                f"--passwords-json-stdin < /tmp/qa-install-secrets --packages-dir /run/furrbyte-live/packages "
                f"--pubkey /etc/furpkg/dev-pkg.pub --initramfs /run/furrbyte-live/live/initramfs.img "
                f"--report-out /tmp/dualboot-report.json",
                timeout=600.0,
            )
            record("dualboot-alongside-install-complete", rc_db == 0 and "INSTALLED_OK" in out_db, "Installed Furrbyte alongside Windows into unallocated middle gap (shared 100M ESP + ext4 /boot + LUKS2+Btrfs)")

            # Verify Windows EFI files & partitions p3/p4 remained 100% untouched
            verify_win = (
                "cat <<'CHKEOF' > /tmp/chk_win.sh\n"
                "#!/bin/bash\n"
                "set -euo pipefail\n"
                "mkdir -p /tmp/wesp2\n"
                "mount -o ro /dev/vda1 /tmp/wesp2\n"
                "test -f /tmp/wesp2/EFI/furrbyte/grubx64.efi\n"
                "grep -q 'Windows Boot Manager' /tmp/wesp2/EFI/furrbyte/grub.cfg\n"
                "grep -q 'chainloader /EFI/Microsoft/Boot/bootmgfw.efi' /tmp/wesp2/EFI/furrbyte/grub.cfg\n"
                "NEW_MGFW=$(sha256sum /tmp/wesp2/EFI/Microsoft/Boot/bootmgfw.efi | awk '{print $1}')\n"
                "NEW_BOOTX64=$(sha256sum /tmp/wesp2/EFI/BOOT/BOOTX64.EFI | awk '{print $1}')\n"
                "OLD_MGFW=$(grep 'bootmgfw.efi' /tmp/win-hashes.txt | awk '{print $1}')\n"
                "OLD_BOOTX64=$(grep 'BOOTX64.EFI' /tmp/win-hashes.txt | awk '{print $1}')\n"
                "umount /tmp/wesp2\n"
                "test \"$NEW_MGFW\" = \"$OLD_MGFW\"\n"
                "test \"$NEW_BOOTX64\" = \"$OLD_BOOTX64\"\n"
                "NEW_P3=$(sha256sum /dev/vda3 | awk '{print $1}')\n"
                "NEW_P4=$(sha256sum /dev/vda4 | awk '{print $1}')\n"
                "OLD_P3=$(awk -F= '/^P3_HASH=/{print $2}' /tmp/win-hashes.txt)\n"
                "OLD_P4=$(awk -F= '/^P4_HASH=/{print $2}' /tmp/win-hashes.txt)\n"
                "test \"$NEW_P3\" = \"$OLD_P3\"\n"
                "test \"$NEW_P4\" = \"$OLD_P4\"\n"
                "efibootmgr | grep -q 'Furrbyte Linux'\n"
                "echo WINDOWS_UNTOUCHED_AND_GRUB_CHAINLOADER_OK=1\n"
                "CHKEOF\n"
                "bash /tmp/chk_win.sh"
            )
            rc_chk, out_chk = sess.run_cmd(verify_win, timeout=180.0)
            record("dualboot-windows-untouched-and-grub-chainloader", rc_chk == 0 and "WINDOWS_UNTOUCHED_AND_GRUB_CHAINLOADER_OK=1" in out_chk, "Verified Windows C:/WinRE/bootmgfw.efi/BOOTX64.EFI preserved bit-for-bit, Windows Boot Manager GRUB entry added, and NVRAM Furrbyte Linux registered")

            sess.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                sess._pump(0.2)
            record("dualboot-live-poweroff", proc.poll() == 0, f"Live ISO shut down cleanly (rc={proc.poll()})")
        finally:
            close_qemu(proc, sess)

        # --- PHASE 2: Detach Live ISO -> Boot Dual-Boot Disk via OVMF NVRAM Furrbyte Linux Entry ---
        inst_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "4",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_shared}",
            "-drive", f"id=tgt0,if=none,format={disk_fmt},file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=1",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
        ]
        proc2, sess2 = spawn_qemu(inst_cmd, args.log_dir / "phase2-dualboot-boot.log")
        try:
            sess2.read_until("Furrbyte LUKS2 passphrase", timeout=120.0)
            sess2.send_line(luks_pass)
            sess2.read_until("LUKS2_UNLOCK_OK=1", timeout=45.0)
            sess2.read_until("furrbyte-dual login:", timeout=120.0)
            record("dualboot-nvram-boot-and-luks2-unlock", True, "Dual-boot disk booted natively via NVRAM Furrbyte Linux -> shared ESP -> /boot -> LUKS2")

            sess2.send_line("root")
            sess2.read_until("Password:", timeout=20.0)
            sess2.send_line("furrbyte-root")
            sess2.read_until("# ", timeout=20.0)

            rc_ver, out_ver = sess2.run_cmd(
                "findmnt -rn -o FSTYPE /boot | grep -qx ext4 && "
                "findmnt -rn -o SOURCE,FSTYPE /boot/efi | grep -q '/dev/vda1 vfat' && "
                "for m in / /home /var/log /.snapshots; do findmnt -rn -o FSTYPE \"$m\" | grep -qx btrfs || exit 1; done && "
                "grep -q 'WIN-BOOTMGFW-SENTINEL-BETA1' /boot/efi/EFI/Microsoft/Boot/bootmgfw.efi && "
                "grep -q 'WIN-FALLBACK-BOOTX64-SENTINEL' /boot/efi/EFI/BOOT/BOOTX64.EFI && "
                "systemctl --failed --no-pager | grep -q '0 loaded units listed' && "
                "echo DUALBOOT_OS_VERIFIED=1"
            )
            record("dualboot-mounts-and-windows-efi-intact", rc_ver == 0 and "DUALBOOT_OS_VERIFIED=1" in out_ver, "Verified /boot ext4, shared ESP /dev/vda1, LUKS2+Btrfs subvols, 0 failed units, and Windows EFI intact after reboot")

            rc_usr, out_usr = sess2.run_cmd(
                "test \"$(id -u alex)\" = 1000 && "
                "id -nG alex | grep -qw wheel && "
                "! getent passwd furuser >/dev/null 2>&1 && "
                "! test -e /home/furuser && "
                "test -u /usr/bin/sudo && "
                "sudo -l -U alex | grep -q '(ALL : ALL) ALL' && "
                "echo CUSTOM_USER_AND_SUDO_OK=1"
            )
            record("dualboot-custom-user-cleanup-and-sudo", rc_usr == 0 and "CUSTOM_USER_AND_SUDO_OK=1" in out_usr, "Verified custom user `alex` has UID 1000 + wheel, live `furuser` removed, and real setuid `sudo` allows %wheel")

            rc_p34, out_p34 = sess2.run_cmd(
                f"NEW_P3=$(sha256sum /dev/vda3 | awk '{{print $1}}') && "
                f"NEW_P4=$(sha256sum /dev/vda4 | awk '{{print $1}}') && "
                f"test \"$NEW_P3\" = \"{p3_hash}\" && "
                f"test \"$NEW_P4\" = \"{p4_hash}\" && "
                f"echo PHASE2_FULL_WIN_PART_HASHES_OK=1",
                timeout=180.0,
            )
            record(
                "dualboot-phase2-full-p3-p4-hashes-unchanged",
                rc_p34 == 0 and "PHASE2_FULL_WIN_PART_HASHES_OK=1" in out_p34,
                "Phase 2 re-verified FULL streaming SHA-256 hashes of Windows C: (/dev/vda3) and WinRE (/dev/vda4) bit-for-bit unchanged",
            )

            sess2.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc2.poll() is None and time.monotonic() < deadline:
                sess2._pump(0.2)
            record("dualboot-installed-poweroff", proc2.poll() == 0, f"Dual-boot system powered off cleanly (rc={proc2.poll()})")
            passed = True
        finally:
            close_qemu(proc2, sess2)
    except Exception as exc:
        passed = False
        error_msg = f"{type(exc).__name__}: {exc}"
        if not checks or checks[-1]["status"] != "FAIL":
            checks.append({"id": "dualboot-unhandled-error", "status": "FAIL", "summary": error_msg})
        print(f"ERROR: {error_msg}", file=sys.stderr, flush=True)
    finally:
        write_report(passed)

    print(f"Beta 1 Dual-Boot Alongside Windows Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

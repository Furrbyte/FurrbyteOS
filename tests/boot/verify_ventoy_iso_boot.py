#!/usr/bin/env python3
"""Furrbyte Linux Beta 1 Ventoy / USB ISO-File Boot E2E Verification:
1. Extract /live/vmlinuz and /live/initramfs.img from the built Live ISO.
2. Pack the full .iso file inside a partition of a virtual USB disk (no CD-ROM attached).
3. Boot QEMU over emulated USB xHCI storage directly via vmlinuz + initramfs.img (furrbyte.live=1).
4. Verify initramfs loads exfat.ko & ntfs3.ko, locates the FURRBYTE_LIVE ISO inside the USB
   partition, mounts it over loop -> SquashFS+OverlayFS, preserves /run/furrbyte-live (339 .fur)
   and /run/furrbyte-usb across switch_root, reaches Live Plasma 6 Wayland autologin, and shuts
   down cleanly.
"""
from __future__ import annotations

import argparse
import json
import os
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

from verify_m7_desktop import QEMU_DESKTOP_DEVICES, ppm_to_png, qmp_screendump  # noqa: E402
from verify_m10_gui_polkit import (  # noqa: E402
    close_qemu,
    spawn_qemu,
    wait_for_live_autologin_session,
)


def create_usb_iso_disk(iso_path: Path, tmp_dir: Path) -> Path:
    """Create a GPT disk image whose partition 1 (ext4) contains `iso_path` without host root."""
    mke2fs_bin = shutil.which("mke2fs") or "/usr/sbin/mke2fs"
    sfdisk_bin = shutil.which("sfdisk") or "/usr/sbin/sfdisk"
    if not Path(mke2fs_bin).exists() or not Path(sfdisk_bin).exists():
        raise FileNotFoundError(f"Missing required host tool(s): mke2fs={mke2fs_bin}, sfdisk={sfdisk_bin}")

    iso_size = iso_path.stat().st_size
    part_mib = (iso_size // (1024 * 1024)) + 512
    part_bytes = part_mib * 1024 * 1024
    part_offset = 1048576  # 1 MiB (sector 2048)

    stage_root = tmp_dir / "usb-root"
    stage_root.mkdir(parents=True, exist_ok=True)
    staged_iso = stage_root / iso_path.name
    shutil.copyfile(iso_path, staged_iso)

    part_img = tmp_dir / "ventoy-part.ext4"
    with part_img.open("wb") as f:
        f.truncate(part_bytes)
    subprocess.run(
        [mke2fs_bin, "-q", "-t", "ext4", "-F", "-L", "VENTOY_SIM", "-d", str(stage_root), str(part_img)],
        check=True,
    )
    shutil.rmtree(stage_root, ignore_errors=True)

    usb_img = tmp_dir / "ventoy-usb.img"
    total_bytes = part_offset + part_bytes + 1048576
    with usb_img.open("wb") as out_f, part_img.open("rb") as in_f:
        out_f.truncate(total_bytes)
        out_f.seek(part_offset)
        while chunk := in_f.read(4 * 1024 * 1024):
            out_f.write(chunk)
    part_img.unlink()

    part_sectors = part_bytes // 512
    sfdisk_script = (
        "label: gpt\n"
        f'start=2048, size={part_sectors}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="Ventoy"\n'
    )
    subprocess.run([sfdisk_bin, "-q", str(usb_img)], input=sfdisk_script, text=True, check=True)
    return usb_img


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Furrbyte Beta 1 Live boot from an ISO file stored on a USB partition.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--xorriso", type=Path, default=Path("/home/furbuild/furrbyte-workspace/artifacts/m9/xorriso-root/bin/xorriso"))
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log-dir", type=Path, required=True)
    ap.add_argument("--screenshots-dir", type=Path)
    ap.add_argument("--tmp-root", type=Path)
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    args = ap.parse_args()

    ws = args.workspace.resolve()
    iso_path = args.iso.resolve()
    xorriso = args.xorriso.resolve()
    tmp_parent = args.tmp_root.resolve() if args.tmp_root else (ws / "tmp")
    tmp_parent.mkdir(parents=True, exist_ok=True)
    args.log_dir.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    if args.screenshots_dir:
        args.screenshots_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict[str, Any]] = []
    screenshots: list[str] = []

    def write_report(passed: bool) -> None:
        report = {
            "schema_version": 1,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "iso_path": str(iso_path),
            "passed": passed,
            "checks": checks,
            "screenshots": screenshots,
        }
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    def record(cid: str, ok: bool, summary: str) -> None:
        checks.append({"id": cid, "status": "PASS" if ok else "FAIL", "summary": summary})
        print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: {summary}", flush=True)
        if not ok:
            write_report(False)
            raise AssertionError(f"[{cid}] {summary}")

    passed = False
    with tempfile.TemporaryDirectory(prefix="furrbyte-ventoy-", dir=str(tmp_parent)) as tmp_str:
        tmp = Path(tmp_str)
        vars_copy = tmp / "OVMF_VARS_ventoy.fd"
        qmp_sock = tmp / "ventoy.qmp"
        shutil.copy2(args.ovmf_vars, vars_copy)

        boot_extract = tmp / "boot-live"
        boot_extract.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                str(xorriso),
                "-osirrox", "on",
                "-indev", str(iso_path),
                "-extract", "/live/vmlinuz", str(boot_extract / "vmlinuz"),
                "-extract", "/live/initramfs.img", str(boot_extract / "initramfs.img"),
            ],
            check=True,
        )
        usb_img = create_usb_iso_disk(iso_path, tmp)
        record(
            "ventoy-simulated-usb-iso-disk-built",
            usb_img.is_file(),
            f"Built GPT USB image containing {iso_path.name} without CD-ROM media",
        )

        qemu_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "6",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
            "-kernel", str(boot_extract / "vmlinuz"),
            "-initrd", str(boot_extract / "initramfs.img"),
            "-append", "furrbyte.live=1 console=ttyS0,115200n8 console=tty0 systemd.show_status=true lsm=landlock,lockdown,yama,integrity,apparmor apparmor=1",
            "-device", "qemu-xhci,id=xhci",
            "-drive", f"id=usb0,if=none,format=raw,snapshot=on,file={usb_img}",
            "-device", "usb-storage,bus=xhci.0,drive=usb0,serial=FURRBYTE-VENTOY-USB",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
            *QEMU_DESKTOP_DEVICES,
            "-qmp", f"unix:{qmp_sock},server=on,wait=off",
        ]
        proc, sess = spawn_qemu(qemu_cmd, args.log_dir / "ventoy-usb-iso-boot.log")
        try:
            sess.read_until(f"Mounted Live ISO file /mnt/usb/{iso_path.name}", timeout=90.0)
            record(
                "ventoy-initramfs-mounted-iso-file",
                True,
                f"Initramfs automatically located and loop-mounted /mnt/usb/{iso_path.name} from USB xHCI partition",
            )

            sess.read_until("furrbyte login:", timeout=180.0)
            sess.send_line("root")
            sess.read_until("Password:", timeout=20.0)
            sess.send_line("furrbyte-root")
            sess.read_until("# ", timeout=20.0)

            rc_fs, out_fs = sess.run_cmd(
                "grep -qw exfat /proc/filesystems && grep -qw ntfs3 /proc/filesystems && "
                "mountpoint -q /run/furrbyte-live && mountpoint -q /run/furrbyte-usb && "
                "test \"$(ls -1 /run/furrbyte-live/packages/*.fur | wc -l)\" = 339 && "
                "echo VENTOY_RUNTIME_MOUNTS_OK=1"
            )
            record(
                "ventoy-fs-modules-and-persistent-mounts",
                rc_fs == 0 and "VENTOY_RUNTIME_MOUNTS_OK=1" in out_fs,
                "Verified exfat + ntfs3 loaded in initramfs, /run/furrbyte-usb active, and 339 .fur packages on /run/furrbyte-live",
            )

            rc_auto = wait_for_live_autologin_session(sess)
            shot_path = ""
            if rc_auto == 0 and args.screenshots_dir:
                time.sleep(2.0)
                ppm = tmp / "ventoy-live.ppm"
                png = args.screenshots_dir / "m10-ventoy-live-autologin.png"
                if qmp_screendump(qmp_sock, ppm) and ppm_to_png(ppm, png):
                    shot_path = str(png)
                    screenshots.append(shot_path)
                if ppm.exists():
                    ppm.unlink()
            record(
                "ventoy-usb-live-autologin-plasma",
                rc_auto == 0,
                f"Live SDDM autologin reached Plasma 6 Wayland when booted from USB ISO file ({shot_path or 'verified headless'})",
            )

            sess.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                sess._pump(0.2)
            record("ventoy-clean-poweroff", proc.poll() == 0, f"Ventoy USB-ISO boot session powered off cleanly (rc={proc.poll()})")
            passed = True
        except (AssertionError, RuntimeError, TimeoutError) as exc:
            if not checks or checks[-1]["status"] != "FAIL":
                checks.append({"id": "ventoy-usb-boot", "status": "FAIL", "summary": str(exc)})
            print(str(exc), file=sys.stderr)
        finally:
            close_qemu(proc, sess)

    write_report(passed)
    print(f"Beta 1 Ventoy USB ISO-File Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

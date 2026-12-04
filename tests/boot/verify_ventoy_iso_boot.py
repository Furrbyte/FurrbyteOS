#!/usr/bin/env python3
"""Furrbyte Linux Beta 1 Ventoy-Style USB exFAT ISO-File Boot E2E Verification:
1. Extract /live/vmlinuz and /live/initramfs.img from the built Live ISO.
2. Pack the full .iso file inside an exFAT partition of a virtual USB disk (no CD-ROM attached),
   simulating Ventoy's exFAT data partition layout (booting the ISO kernel+initramfs directly via
   QEMU -kernel/-initrd to validate initramfs exFAT loop-ISO discovery without requiring the
   third-party Ventoy binary).
3. Boot QEMU over emulated USB xHCI storage directly via vmlinuz + initramfs.img (furrbyte.live=1).
4. Verify initramfs loads exfat.ko & ntfs3.ko, mounts the exFAT USB partition, locates the
   FURRBYTE_LIVE ISO inside it, mounts it over loop -> SquashFS+OverlayFS, preserves
   /run/furrbyte-live and /run/furrbyte-usb (fstype=exfat) across switch_root, reaches Live
   Plasma 6 Wayland autologin, and shuts down cleanly.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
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


def _exfat_boot_checksum(sectors_0_to_10: bytes) -> int:
    checksum = 0
    for idx, byte in enumerate(sectors_0_to_10):
        if idx in (106, 107, 112):
            continue
        checksum = ((((checksum & 1) << 31) | (checksum >> 1)) + byte) & 0xFFFFFFFF
    return checksum


def _exfat_table_checksum(data: bytes) -> int:
    checksum = 0
    for byte in data:
        checksum = ((((checksum & 1) << 31) | (checksum >> 1)) + byte) & 0xFFFFFFFF
    return checksum


def _exfat_entry_set_checksum(data: bytes) -> int:
    checksum = 0
    for idx, byte in enumerate(data):
        if idx in (2, 3):
            continue
        checksum = ((((checksum & 1) << 15) | (checksum >> 1)) + byte) & 0xFFFF
    return checksum


def _exfat_name_hash(name: str) -> int:
    checksum = 0
    for byte in name.upper().encode("utf-16-le"):
        checksum = ((((checksum & 1) << 15) | (checksum >> 1)) + byte) & 0xFFFF
    return checksum


def build_exfat_partition_image(
    iso_path: Path,
    part_img: Path,
    *,
    label: str = "VENTOY_SIM",
    partition_offset_sectors: int = 2048,
) -> int:
    """Create a valid rootless exFAT partition image containing `iso_path` in the root directory.

    Returns the total partition size in bytes.
    """
    sector_size = 512
    bytes_per_sector_shift = 9  # 512 B
    sectors_per_cluster_shift = 6  # 32 KiB clusters
    sectors_per_cluster = 1 << sectors_per_cluster_shift
    cluster_size = sector_size * sectors_per_cluster

    iso_size = iso_path.stat().st_size
    iso_clusters = max(1, math.ceil(iso_size / cluster_size))
    # Clusters: 2=bitmap, 3=upcase, 4=root dir, 5..(5+iso_clusters-1)=ISO file, plus spare headroom
    extra_clusters = 512
    cluster_count = 3 + iso_clusters + extra_clusters

    fat_offset = 24  # Immediately after Main (0..11) + Backup (12..23) boot regions
    fat_entries = cluster_count + 2
    fat_length = math.ceil((fat_entries * 4) / sector_size)
    # Align cluster heap to 1 MiB boundary (2048 sectors)
    cluster_heap_offset = max(2048, ((fat_offset + fat_length + 2047) // 2048) * 2048)
    volume_length = cluster_heap_offset + cluster_count * sectors_per_cluster
    part_bytes = volume_length * sector_size

    # 1. Build Main Boot Sector (sector 0) + Extended Boot Sectors (1..8) + OEM (9) + Reserved (10)
    vbr = bytearray(sector_size)
    vbr[0:3] = b"\xeb\x76\x90"
    vbr[3:11] = b"EXFAT   "
    struct.pack_into(
        "<QQIIIIIIHBBBB",
        vbr,
        64,
        partition_offset_sectors,  # PartitionOffset
        volume_length,             # VolumeLength
        fat_offset,                # FatOffset
        fat_length,                # FatLength
        cluster_heap_offset,       # ClusterHeapOffset
        cluster_count,             # ClusterCount
        4,                         # FirstClusterOfRootDirectory (cluster 4)
        0x46555252,                # VolumeSerialNumber ('FURR')
        0x0100,                    # FileSystemRevision 1.00
        0,                         # VolumeFlags (low byte)
        0,                         # VolumeFlags (high byte)
        bytes_per_sector_shift,    # BytesPerSectorShift
        sectors_per_cluster_shift, # SectorsPerClusterShift
    )
    vbr[110] = 1     # NumberOfFats
    vbr[111] = 0x80  # DriveSelect
    vbr[112] = 0xFF  # PercentInUse (unknown)
    vbr[510:512] = b"\x55\xaa"

    boot_11 = bytearray(11 * sector_size)
    boot_11[0:sector_size] = vbr
    for ext_idx in range(1, 9):
        boot_11[ext_idx * sector_size + 510 : ext_idx * sector_size + 512] = b"\x55\xaa"
    boot_csum = _exfat_boot_checksum(bytes(boot_11))
    boot_region = bytes(boot_11) + struct.pack("<I", boot_csum) * (sector_size // 4)

    # 2. Build FAT table (entries 0..cluster_count+1)
    fat_buf = bytearray(fat_length * sector_size)
    struct.pack_into("<IIIII", fat_buf, 0, 0xFFFFFFF8, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
    for idx in range(iso_clusters):
        cnum = 5 + idx
        nxt = (cnum + 1) if (idx + 1 < iso_clusters) else 0xFFFFFFFF
        struct.pack_into("<I", fat_buf, cnum * 4, nxt)

    # 3. Cluster 2: Allocation Bitmap
    bitmap_len = math.ceil(cluster_count / 8)
    bitmap = bytearray(cluster_size)
    allocated_total = 3 + iso_clusters  # clusters 2, 3, 4 + iso_clusters
    for bit_idx in range(allocated_total):
        bitmap[bit_idx >> 3] |= 1 << (bit_idx & 7)

    # 4. Cluster 3: Up-case Table (ASCII 0x0000..0x007F)
    upcase_entries = [ord(chr(i).upper()) if 0x61 <= i <= 0x7A else i for i in range(128)]
    upcase_raw = struct.pack("<" + "H" * len(upcase_entries), *upcase_entries)
    upcase_csum = _exfat_table_checksum(upcase_raw)
    upcase_cluster = bytearray(cluster_size)
    upcase_cluster[: len(upcase_raw)] = upcase_raw

    # 5. Cluster 4: Root Directory (Volume Label + Bitmap + Up-case + File Entry Set)
    root_dir = bytearray(cluster_size)
    pos = 0

    # 0x83 Volume Label
    lbl_trimmed = label[:11]
    lbl_utf16 = lbl_trimmed.encode("utf-16-le")
    e_lbl = bytearray(32)
    e_lbl[0] = 0x83
    e_lbl[1] = len(lbl_trimmed)
    e_lbl[2 : 2 + len(lbl_utf16)] = lbl_utf16
    root_dir[pos : pos + 32] = e_lbl
    pos += 32

    # 0x81 Allocation Bitmap
    e_bmp = bytearray(32)
    e_bmp[0] = 0x81
    struct.pack_into("<IQ", e_bmp, 20, 2, bitmap_len)
    root_dir[pos : pos + 32] = e_bmp
    pos += 32

    # 0x82 Up-case Table
    e_up = bytearray(32)
    e_up[0] = 0x82
    struct.pack_into("<I", e_up, 4, upcase_csum)
    struct.pack_into("<IQ", e_up, 20, 3, len(upcase_raw))
    root_dir[pos : pos + 32] = e_up
    pos += 32

    # 0x85 File + 0xC0 Stream Extension + 0xC1 File Name entries
    fname = iso_path.name
    name_chunks = [fname[i : i + 15] for i in range(0, len(fname), 15)]
    secondary_count = 1 + len(name_chunks)
    entry_set = bytearray(32 * (1 + secondary_count))

    # File Directory Entry (0x85)
    entry_set[0] = 0x85
    entry_set[1] = secondary_count
    struct.pack_into("<H", entry_set, 4, 0x0020)  # Archive attribute
    dos_ts = 0x58210000  # 2024-01-01 00:00:00
    struct.pack_into("<III", entry_set, 8, dos_ts, dos_ts, dos_ts)

    # Stream Extension (0xC0)
    s_off = 32
    entry_set[s_off] = 0xC0
    entry_set[s_off + 1] = 0x01  # AllocationPossible=1, NoFatChain=0 (FAT chain populated)
    entry_set[s_off + 3] = len(fname)
    struct.pack_into("<H", entry_set, s_off + 4, _exfat_name_hash(fname))
    struct.pack_into("<Q", entry_set, s_off + 8, iso_size)
    struct.pack_into("<I", entry_set, s_off + 20, 5)
    struct.pack_into("<Q", entry_set, s_off + 24, iso_size)

    # File Name Entries (0xC1)
    for idx, chunk in enumerate(name_chunks):
        n_off = 64 + idx * 32
        entry_set[n_off] = 0xC1
        entry_set[n_off + 1] = 0x00
        chunk_utf16 = chunk.encode("utf-16-le")
        entry_set[n_off + 2 : n_off + 2 + len(chunk_utf16)] = chunk_utf16

    set_csum = _exfat_entry_set_checksum(bytes(entry_set))
    struct.pack_into("<H", entry_set, 2, set_csum)
    root_dir[pos : pos + len(entry_set)] = entry_set

    # 6. Write complete exFAT partition image streaming the ISO payload
    with part_img.open("wb") as out_f:
        out_f.truncate(part_bytes)
        out_f.seek(0)
        out_f.write(boot_region)   # Main Boot Region (sectors 0..11)
        out_f.write(boot_region)   # Backup Boot Region (sectors 12..23)
        out_f.seek(fat_offset * sector_size)
        out_f.write(fat_buf)
        heap_byte_offset = cluster_heap_offset * sector_size
        out_f.seek(heap_byte_offset)
        out_f.write(bitmap)          # Cluster 2
        out_f.write(upcase_cluster)  # Cluster 3
        out_f.write(root_dir)        # Cluster 4
        with iso_path.open("rb") as iso_f:
            while chunk_bytes := iso_f.read(4 * 1024 * 1024):
                out_f.write(chunk_bytes)

    return part_bytes


def create_usb_iso_disk(iso_path: Path, tmp_dir: Path) -> Path:
    """Create a GPT disk image whose partition 1 (exFAT) contains `iso_path` without host root."""
    sfdisk_bin = shutil.which("sfdisk") or "/usr/sbin/sfdisk"
    if not Path(sfdisk_bin).exists():
        raise FileNotFoundError(f"Missing required host tool: sfdisk={sfdisk_bin}")

    part_offset = 1048576  # 1 MiB (sector 2048)
    part_img = tmp_dir / "ventoy-part.exfat"
    part_bytes = build_exfat_partition_image(
        iso_path,
        part_img,
        label="VENTOY_SIM",
        partition_offset_sectors=part_offset // 512,
    )

    usb_img = tmp_dir / "ventoy-usb.img"
    total_bytes = part_offset + part_bytes + 1048576
    with usb_img.open("wb") as out_f, part_img.open("rb") as in_f:
        out_f.truncate(total_bytes)
        out_f.seek(part_offset)
        while chunk := in_f.read(4 * 1024 * 1024):
            out_f.write(chunk)
    part_img.unlink()

    part_sectors = part_bytes // 512
    # Microsoft Basic Data GUID (EBD0A0A2-...) matches real Ventoy exFAT USB partitions
    sfdisk_script = (
        "label: gpt\n"
        f'start=2048, size={part_sectors}, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="Ventoy"\n'
    )
    subprocess.run([sfdisk_bin, "-q", str(usb_img)], input=sfdisk_script, text=True, check=True)
    return usb_img


def main() -> int:
    from verify_m7_desktop import QEMU_DESKTOP_DEVICES, ppm_to_png, qmp_screendump
    from verify_m10_gui_polkit import (
        close_qemu,
        spawn_qemu,
        wait_for_live_autologin_session,
    )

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
    error_msg: str | None = None

    def write_report(passed: bool) -> None:
        report: dict[str, Any] = {
            "schema_version": 1,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "iso_path": str(iso_path),
            "usb_partition_fstype": "exfat",
            "passed": passed,
            "checks": checks,
            "screenshots": screenshots,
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
    try:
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
            f"Built GPT exFAT USB image containing {iso_path.name} without CD-ROM media",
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
                "findmnt -rn -o FSTYPE /run/furrbyte-usb | grep -qx exfat && "
                "test \"$(ls -1 /run/furrbyte-live/packages/*.fur | wc -l)\" = 360 && "
                "echo VENTOY_RUNTIME_MOUNTS_OK=1"
            )
            record(
                "ventoy-fs-modules-and-persistent-mounts",
                rc_fs == 0 and "VENTOY_RUNTIME_MOUNTS_OK=1" in out_fs,
                "Verified exfat + ntfs3 loaded in initramfs, /run/furrbyte-usb mounted as exfat, and 360 .fur packages on /run/furrbyte-live",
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
        finally:
            close_qemu(proc, sess)
    except Exception as exc:
        passed = False
        error_msg = f"{type(exc).__name__}: {exc}"
        if not checks or checks[-1]["status"] != "FAIL":
            checks.append({"id": "ventoy-usb-boot", "status": "FAIL", "summary": error_msg})
        print(f"ERROR: {error_msg}", file=sys.stderr, flush=True)
    finally:
        write_report(passed)

    print(f"Beta 1 Ventoy USB ISO-File Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

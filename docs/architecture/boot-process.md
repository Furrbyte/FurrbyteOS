# Boot Process Architecture

**Milestone Scope:** M1 — Bootstrap (UEFI console boot) through Beta 1 UEFI Live ISO, dual-boot, and encrypted LUKS2+Btrfs installed boot
**Status:** Implemented and verified end-to-end in QEMU/OVMF (`verify_m8_m9_live_install.py`, `verify_beta1_dualboot.py`, `verify_m10_gui_polkit.py`, `verify_ventoy_iso_boot.py`)

---

## 1. Installed & Live UEFI Boot Chain

### Installed Encrypted System (UEFI -> GRUB -> Initramfs -> LUKS2+Btrfs -> systemd)

```text
UEFI Firmware (OVMF / x86_64 UEFI, Secure Boot disabled)
  -> NVRAM entry "Furrbyte Linux" (\EFI\furrbyte\grubx64.efi) or fallback (\EFI\BOOT\BOOTX64.EFI in wipe-disk mode)
  -> Standalone GRUB 2.14 x86_64-efi with embedded loader config (searches ESP by FS UUID -> configfile /EFI/furrbyte/grub.cfg)
  -> /EFI/furrbyte/grub.cfg loads vmlinuz-* + initramfs-*.img (and optionally chainloads Windows Boot Manager)
  -> Unified initramfs unlocks LUKS2 (cryptsetup open --allow-discards -> /dev/mapper/furrbyte_root)
  -> Mounts Btrfs subvolumes (@, @home, @var-log, @snapshots) -> switch_root -> /sbin/init (systemd 259.1)
  -> graphical.target -> SDDM -> KDE Plasma 6 Wayland
```

### Live ISO / Ventoy Boot Chain

```text
UEFI Firmware -> El Torito / EFI\BOOT\BOOTX64.EFI (standalone GRUB with embedded Live menu)
  -> /live/vmlinuz + /live/initramfs.img (furrbyte.live=1, optional iso-scan/filename= / furrbyte.build_id=)
  -> Unified initramfs mounts LABEL=FURRBYTE_LIVE directly or recursively scans attached partitions (exfat/ntfs3/vfat/ext2-4/btrfs) for matching ISO -> losetup
  -> SquashFS+Zstd (/live/filesystem.squashfs) + OverlayFS -> /run (tmpfs nosuid,nodev,size=25%) -> switch_root -> systemd
```

---

## 2. Partition Layouts & Boot Artifact Placement

### M1 Bootable Reference Image (QEMU/OVMF)

| Partition | Type / GUID | Filesystem | Mount Point | Contents |
| --- | --- | --- | --- | --- |
| `p1` | EFI System Partition (`C12A7328-F81F-11D2-BA4B-00A0C93EC93B`) | FAT32 | `/boot/efi` | Standalone GRUB EFI binary (`\EFI\BOOT\BOOTX64.EFI`, with embedded loader config chaining to `/EFI/furrbyte/grub.cfg`) |
| `p2` | Linux filesystem (`0FC63DAF-8483-4772-8E79-3D69D8477DE4`) | ext4 | `/` | Minimal Furrbyte root filesystem, `/boot/vmlinuz-*`, `/lib/systemd/systemd` |

**Rootless Assembly Strategy:** Test disk images are assembled without `losetup`, `mount`, or host `root` privileges using userspace tools (`sfdisk`, `mkfs.vfat`, `mcopy`/`mmd` from `mtools`, `mke2fs -d <rootfs>`, and `dd`/`truncate`).

### Installer Production Layouts (`furrbyte-installer`)

All installed root partitions use the GPT Linux filesystem type GUID `0FC63DAF-8483-4772-8E79-3D69D8477DE4`. All three modes install a standalone GRUB binary (`grub-mkstandalone`) whose embedded `boot/grub/grub.cfg` locates the ESP by filesystem UUID and executes `configfile /EFI/furrbyte/grub.cfg`:

| Mode | Partitions & Layering | Kernel, Initramfs & Bootloader Placement |
| --- | --- | --- |
| `wipe-disk` | `p1`: `512 MiB` FAT32 ESP (`FURRBYTEESP`)<br>`p2`: LUKS2 (`0FC63DAF-...`) -> Btrfs (`@`, `@home`, `@var-log`, `@snapshots`) | Standalone GRUB at `\EFI\BOOT\BOOTX64.EFI` and `\EFI\furrbyte\grubx64.efi`; kernel + initramfs on ESP under `/boot/vmlinuz-*` and `/boot/initramfs-*.img` |
| `alongside` | Reuses existing Windows/OS FAT32 ESP (never formatted; requires `>= 64 MiB` free)<br>Appends unencrypted `512 MiB` `ext4` `/boot` (`FURRBYTEBOOT`) + LUKS2 (`0FC63DAF-...`) -> Btrfs root in unallocated GPT gap | Preserves existing `\EFI\BOOT\BOOTX64.EFI`; installs GRUB to `\EFI\furrbyte\grubx64.efi` + `\EFI\furrbyte\grub.cfg` (with `Windows Boot Manager` chainloader) and requires UEFI NVRAM `Furrbyte Linux` registration via `efibootmgr`; kernel + initramfs stored on the unencrypted `ext4` `/boot` partition |
| `use-partition` | Reuses existing FAT32 ESP (`>= 64 MiB` free required)<br>Sets target partition GPT type to `0FC63DAF-8483-4772-8E79-3D69D8477DE4` and formats as LUKS2 -> Btrfs root | Preserves existing `\EFI\BOOT\BOOTX64.EFI`; installs GRUB, kernel (`vmlinuz-*`), and initramfs (`initramfs-*.img`) under `\EFI\furrbyte\` on the shared ESP and requires UEFI NVRAM registration via `efibootmgr` |

---

## 3. Initramfs, Storage Drivers & Platform Support

- **Unified Initramfs (`installer/scripts/build-initramfs.sh`):** Built reproducibly (`SOURCE_DATE_EPOCH`, sorted `cpio --reproducible`, `gzip -n`) strictly from target rootfs binaries. Handles both Live ISO boot (`furrbyte.live=1`, `iso-scan/filename=`, `furrbyte.build_id=`) and encrypted installed root unlock (`rd.luks.uuid=...`, `cryptsetup open --allow-discards`).
- **Built-in Boot Storage Drivers (`system/kernel/alpha-x86_64.config`):** NVMe (`BLK_DEV_NVME`), Intel VMD (`VMD`), SATA/AHCI (`SATA_AHCI`), USB mass storage/UAS (`USB_STORAGE`, `USB_UAS`), eMMC/SD (`MMC`, `MMC_BLOCK`, `MMC_SDHCI`, `MMC_SDHCI_PCI`), QEMU VirtIO (`VIRTIO_BLK`, `VIRTIO_SCSI`), and VMware (`VMWARE_PVSCSI`, `FUSION_SPI`, `FUSION_SAS`) are compiled directly into `vmlinuz` (`=y`).
- **Serial Console Hardening:** Bare-metal installations do **not** enable GRUB serial input, `console=ttyS0`, or `furrbyte-askpass` serial prompting by default. Serial console support is enabled automatically only when the live environment itself was booted with `console=ttyS0` (such as headless QEMU automated verification runs).
- **Unsupported Hypervisors / Firmware Modes:**
  - **UEFI Secure Boot:** Unsigned GRUB EFI binaries are currently shipped; Secure Boot must be disabled before installation (checked fail-closed via `/sys/firmware/efi/efivars/SecureBoot-*`).
  - **Microsoft Hyper-V:** Hyper-V paravirtualized drivers (`hv_vmbus`, `hv_storvsc`, `hyperv_keyboard`) are not enabled in the current kernel configuration and Hyper-V guests are unsupported.

---

## 4. Runtime Host Independence

The target root filesystem MUST have zero runtime dependencies on the build host:

- Dynamic linker inside target binaries must strictly resolve to `/lib64/ld-linux-x86-64.so.2` within the target rootfs (verified via `readelf -l` and `ldd` inside the target sysroot).
- No RPATH/RUNPATH entries pointing to `/tools`, `$FURRBYTE_WORKSPACE`, or host `/usr/lib`.
- Automated verification checks run inside QEMU (`qemu-system-x86_64` + OVMF UEFI firmware) with `console=ttyS0` active for deterministic serial output capture.

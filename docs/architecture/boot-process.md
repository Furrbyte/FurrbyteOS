# Boot Process Architecture

**Milestone Scope:** M1 — Bootstrap (UEFI console boot) & target M5/M8 evolution  
**Status:** Design specification (boot artifacts not yet built in M1.0)

---

## 1. M1 Conceptual & Concrete Boot Chain

```text
UEFI Firmware (OVMF x86_64)
  -> GPT ESP (\EFI\BOOT\BOOTX64.EFI — GRUB 2.14 x86_64-efi)
  -> GRUB loads /boot/vmlinuz-6.18.10-furrbyte
  -> Linux Kernel 6.18.10 mounts rootfs (PARTUUID=... ext4, rw/ro)
  -> /sbin/init -> systemd 259.1 (PID 1)
  -> multi-user.target -> getty@tty1.service & serial-getty@ttyS0.service
  -> util-linux agetty + shadow login (unprivileged user + root console)
  -> GNU Bash 5.3 + GNU Coreutils 9.10
```

---

## 2. M1 Disk Image Layout vs. M5/M8 Target Layout

### M1 Bootable Test Image (QEMU/OVMF)

| Partition | Type / GUID | Filesystem | Mount Point | Contents |
| --- | --- | --- | --- | --- |
| `p1` | EFI System Partition (`C12A7328-F81F-11D2-BA4B-00A0C93EC93B`) | FAT32 | `/boot/efi` | `\EFI\BOOT\BOOTX64.EFI` (standalone GRUB EFI image), `grub.cfg` |
| `p2` | Linux x86_64 root (`4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709`) | ext4 | `/` | Minimal Furrbyte root filesystem, `/boot/vmlinuz-*`, `/lib/systemd/systemd` |

**Rootless Assembly Strategy:** M1 disk images will be assembled without `losetup`, `mount`, or host `root` privileges using userspace tools (`sfdisk`, `mkfs.vfat`, `mcopy`/`mmd` from `mtools`, `mke2fs -d <rootfs>`, and `dd`/`truncate`).

### Target Production Layout (M5 / M8 Installer)

| Partition | Layering | Purpose |
| --- | --- | --- |
| `p1` | FAT32 ESP | UEFI bootloader + kernel/initramfs or UKI (when signed boot is designed) |
| `p2` | LUKS2 (`cryptsetup`) -> Btrfs subvolumes (`@`, `@home`, `@snapshots`, `@var_log`) | Encrypted root with atomic snapshot rollback capability |

---

## 3. Direct Kernel Root Mount vs. Initramfs

- **M1 Bootstrap:** The M1 kernel configuration will compile VirtIO block/PCI, AHCI/NVMe, GPT, and `ext4` drivers directly into `vmlinuz` (`=y`), enabling direct kernel root mount without requiring an initramfs generator in M1. (Recorded as [Unresolved Question Q2](unresolved-questions.md#q2-m1-initramfs-vs-built-in-kernel-drivers)).
- **M5 / M8 Encrypted Root:** Once LUKS2 encrypted root is introduced, an initramfs (or `systemd`-based early userspace) is mandatory to prompt for keys/unlock LUKS2 volumes before mounting the Btrfs root subvolume.

---

## 4. Runtime Host Independence

The target root filesystem MUST have zero runtime dependencies on the build host:

- Dynamic linker inside target binaries must strictly resolve to `/lib64/ld-linux-x86-64.so.2` within the target rootfs (verified via `readelf -l` and `ldd` inside the target sysroot).
- No RPATH/RUNPATH entries pointing to `/tools`, `$FURRBYTE_WORKSPACE`, or host `/usr/lib`.
- All M1 verification checks run inside QEMU (`qemu-system-x86_64` + OVMF UEFI firmware) with serial output captured to build logs for deterministic automated login verification.

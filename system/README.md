# System Configuration (`system/`)

**Target Milestones:** M1.4–M1.5 (minimal kernel config) & M5+ (full system hardening/policies)  
**Status:** Partially implemented (`M1` kernel config implemented; broader `system/` subtrees planned)

## Implemented (`M1`)

- `system/kernel/m1-x86_64.config` — deterministic Kconfig fragment merged over Linux `6.18.10` `defconfig` enabling UEFI/GPT boot, `ext4`/`vfat`/POSIX ACLs, VirtIO/AHCI storage, serial/framebuffer consoles, cgroups v2, namespaces, and networking for M1 (`systemd 259.1` + QEMU/OVMF).
- M1 `/etc` runtime baseline (`os-release`, `fstab`, `profile`, `hosts`, `grub.cfg`, `furuser`, `getty@tty1`, `serial-getty@ttyS0`) is generated deterministically in [`bootstrap/recipes/stage4/02-rootfs-config.sh`](../bootstrap/recipes/stage4/02-rootfs-config.sh).

## Planned (M5+)

- Dedicated policy units, hardened sysctl/kmod profiles, and initramfs / LUKS2 configuration under `system/{init,boot,services,filesystem,configuration}/`.

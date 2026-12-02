# ADR-0011: Furrbyte Linux Installer Architecture, LUKS2 + Btrfs Layout, and Device Safety Guardrails

- **Status:** Accepted
- **Date:** 2026-12-02
- **Scope:** M8 (Installer Backend & UI), M9 (Live ISO), M10 (Developer Alpha E2E)

---

## Context

Furrbyte Linux targets full-disk encryption by default (`UEFI/GPT + LUKS2 + Btrfs` with structured subvolumes) and requires an installer backend in Rust (`furrbyte-installer`) shared by both the CLI/automated verification harness and the graphical Qt/QML installer UI. Destructive disk operations carry high operational risk during development and testing, so strict hardware/device identity guardrails are mandatory.

## Decision

1. **Shared Rust Backend (`installer/`):**
   - Implement `furrbyte-installer` in Rust (`libfurinstall` + `furrbyte-installer` CLI) producing deterministic JSON plans (`plan`) and JSON execution reports (`install`).
   - Graphical Qt/QML UI drives this exact backend via JSON plan/progress interfaces rather than reimplementing partitioning or package logic in UI code.

2. **Fail-Closed Device Safety Verification:**
   - Every destructive operation MUST verify all of the following before touching the block device:
     - Exact target block device path (canonicalized `/dev/...`, no host root/boot/swap partition or mounted filesystem).
     - Exact disk serial number (`--expect-serial`, verified from `/sys/block/<dev>/serial` or `udev`/`lsblk`).
     - Exact disk capacity in bytes (`--expect-size-bytes`, verified from `/sys/block/<dev>/size * 512`).
     - Explicit `--confirm-destructive-format` flag (absent in `--dry-run` and `plan`).
   - Any mismatch aborts immediately with non-zero exit code before invoking `sfdisk`, `mkfs`, or `cryptsetup`.

3. **Default Disk Layout (`UEFI/GPT + LUKS2 + Btrfs`):**
   - Partition 1: `512 MiB` GPT EFI System Partition (`C12A7328-F81F-11D2-BA4B-00A0C93EC93B`), `FAT32`, mounted at `/boot/efi`.
   - Partition 2: Remaining disk space, `LUKS2` container (`cryptsetup luksFormat --type luks2`) mapped as `/dev/mapper/furrbyte_root`.
   - Inside `furrbyte_root`: `Btrfs` filesystem with subvolumes:
     - `@` -> `/`
     - `@home` -> `/home`
     - `@var-log` -> `/var/log`
     - `@snapshots` -> `/.snapshots`
   - Boot chain: UEFI -> GRUB (`EFI/BOOT/BOOTX64.EFI` & `EFI/furrbyte/grubx64.efi`) -> Linux `6.18.10-furrbyte-alpha` + Furrbyte LUKS2 initramfs (unlocks LUKS2 container, mounts `subvol=@`, switches root to systemd).

4. **Package Installation & Clean Target Identity:**
   - Target rootfs is populated exclusively from verified signed `.fur` packages via `furpkg init` + `furpkg install --root <target> --pubkey <pubkey>`.
   - `/etc/machine-id` is written empty (or uninitialized) so the installed system generates a unique machine identity on first boot; no private signing keys or live-session artifacts are copied.

## Consequences

- Automated QEMU tests and human users share identical partitioning, encryption, subvolume, and package installation logic.
- Physical host disks cannot be accidentally formatted even if device enumeration order changes inside a VM or test environment.

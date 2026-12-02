# ADR-0002: Core Runtime Baseline (`glibc`, `systemd`, `GRUB UEFI`)

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1 — Bootstrap

## Context

Furrbyte's target product is a desktop + OPSEC workstation running KDE Plasma 6 on Wayland alongside strict system service isolation. The core ABI, compiler toolchain, init system, and boot protocol must be fixed early because nearly every downstream package depends on them.

## Decision

Fix the initial M1 `x86_64` core stack aligned with LFS 13.0 (systemd):

- **Architecture:** `x86_64` (`x86_64-furrbyte-linux-gnu` target triplet)
- **Toolchain:** GNU Binutils `2.46.0`, GCC `15.2.0`
- **C Library:** `glibc 2.43`
- **Kernel:** Upstream Linux `6.18.10` LTS
- **Init / Service Manager:** `systemd 259.1` (SysVinit is excluded)
- **Core Shell & Utilities:** GNU Bash `5.3`, GNU Coreutils `9.10`
- **Bootloader & Firmware Target:** UEFI (`OVMF` in QEMU) + GPT + GRUB `2.14` (`x86_64-efi`)

## Consequences

- `glibc` provides full ABI compatibility for upstream KDE Plasma 6, Qt 6, Wayland, and systemd without musl patching overhead.
- `systemd` unifies PID 1 initialization, journald logging, session/seat management (`logind`), and service-level sandboxing (`ProtectSystem`, `DynamicUser`, cgroups v2).
- Requiring UEFI + GPT simplifies M1 boot and aligns directly with M5/M8 LUKS2 + Btrfs installer targets.

## Security & Reproducibility Impact

- Pinning exact upstream release versions prevents silent toolchain drift across builds.
- Standardizing on `systemd` enables consistent service hardening baselines in M5 without maintaining dual init scripts.

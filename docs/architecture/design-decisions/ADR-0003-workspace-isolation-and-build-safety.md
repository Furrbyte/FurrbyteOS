# ADR-0003: Workspace Isolation and Host Build Safety

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1 — Bootstrap

## Context

Bootstrapping a Linux distribution from source involves compiling a cross-toolchain, populating a target root filesystem, and assembling disk images. If run carelessly, build scripts can corrupt host `/usr`, `/etc`, or `/boot`, pollute the Git checkout, or require dangerous `root` privileges.

Additionally, the current developer workstation runs Windows 11 Pro (without an installed WSL2 distro or Linux toolchain), which cannot natively execute Linux ELF binaries or LFS cross-compilation toolchains.

## Decision

1. **External Build Workspace (`FURRBYTE_WORKSPACE`):** All downloaded tarballs, intermediate objects, cross-tools, target rootfs, logs, and disk images MUST reside in a dedicated directory outside the Git repository and outside forbidden host OS paths (`/`, `/bin`, `/boot`, `/dev`, `/etc`, `/lib`, `/lib64`, `/proc`, `/root`, `/run`, `/sbin`, `/sys`, `/usr`, `/var`, `C:\`, `C:\Windows`, etc.).
2. **No Host Root Execution:** Host validation and workspace initialization refuse `uid == 0` on POSIX by default. Package build recipes must run unprivileged (`fakeroot`/user namespaces when file ownership metadata is needed).
3. **Rootless Disk Image Assembly:** UEFI GPT disk images (`ESP` + `ext4` rootfs) must be constructed in userspace (`sfdisk`, `mkfs.vfat`, `mtools`, `mke2fs -d`) without host loop-device mounts or modifying physical disks.
4. **Sanitized Build Environment:** Builds invoke a scrubbed `env -i` profile (`LC_ALL=POSIX`, `FURRBYTE_TGT=x86_64-furrbyte-linux-gnu`, explicit workspace `PATH` and `CONFIG_SITE`).
5. **Linux Build Host Requirement:** `host-check` strictly requires `x86_64` Linux and fails closed on Windows or non-Linux hosts.

## Consequences

- Developers on Windows 11 must provision an `x86_64` Linux build environment (WSL2 Linux distro, local Linux VM, or dedicated Linux builder) before executing M1.2+ compilation.
- Automated `workspace-check` guards prevent accidental writes into Git or host OS roots before any recipe executes.

## Security & Reproducibility Impact

- Eliminates host-contamination bugs where host libraries or environment variables (`LD_LIBRARY_PATH`, locale settings) leak into target builds.
- Protects the workstation from destructive partitioning, bootloader overwrites, or root-privileged build script bugs.

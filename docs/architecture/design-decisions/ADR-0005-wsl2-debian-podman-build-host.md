# ADR-0005: WSL2 Debian + Rootless Podman Build Host on NVMe `E:`

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1.1 — Linux Build Environment

## Context

The Furrbyte development workstation runs Windows 11 Pro (`x86_64`) with an AMD Ryzen 9 9900X CPU (12C/24T), ~64 GiB RAM, and three volumes:
- `C:` (NVMe SSD, ~42 GiB free — insufficient for M1 source builds and VM images)
- `D:` (SATA HDD — unsuitable for heavy C/C++ cross-compilation I/O)
- `E:` (Samsung SSD 990 EVO Plus 2TB NVMe, >420 GiB free — ideal for build host and workspace)

M1 compilation requires an `x86_64` Linux build environment capable of LFS cross-compilation, isolated chroot/user namespaces, rootless disk image assembly, and QEMU/OVMF verification, while keeping the host OS Windows 11 Pro clean and unmodified by target Linux artifacts.

## Decision

1. **WSL2 Debian as Build Host Only:** Provision an isolated `WSL2 (Debian)` distribution (`furrbyte-builder`) stored strictly on NVMe **`E:\FurrbyteLinux\wsl`** (120 GiB VHDX), with `.wslconfig` placing the WSL2 swap file on `E:\FurrbyteLinux\swap.vhdx` (initially `16GB` RAM / `12` CPUs, expanded during M1.3 to `32GB` RAM / `20` CPUs, `nestedVirtualization=true`).
2. **Strict Separation from Furrbyte OS:** WSL2 Debian is solely an engineering build host (comparable to an LFS host OS) and NEVER becomes part of Furrbyte Linux's target rootfs, packages, or runtime dependencies.
3. **Native ext4 Build Workspace:** Primary LFS compilation (`sources`, `toolchain`, `build`, `staging`, `rootfs`, `artifacts`, `logs`, `cache`) runs inside the WSL2 native ext4 filesystem (`/home/furbuild/furrbyte-workspace`), avoiding slow Windows/NTFS `/mnt/*` cross-FS I/O and permission translation bugs. A mirror workspace on `E:\FurrbyteLinux\workspace` may hold verified downloaded tarballs.
4. **Rootless Podman Secondary Isolation:** Install rootless `podman` (`uidmap`, `slirp4netns`, `fuse-overlayfs`) inside `furrbyte-builder` for reproducible containerized build steps and CI parity.
5. **Hypervisor Prerequisite:** WSL2 requires the Windows Hypervisor to be active at boot (`HypervisorPresent = True`). If currently inactive (`HypervisorPresent = False`), enabling it (`bcdedit /set hypervisorlaunchtype auto`) and rebooting Windows must be explicitly approved and executed by the workstation administrator before running WSL2 builds.

## Consequences

- `C:` and HDD `D:` remain untouched by Linux disk images and build outputs.
- Developer workflows benefit from direct PowerShell/IDE terminal integration (`wsl -d furrbyte-builder`).
- Until the Windows Hypervisor is enabled and Windows rebooted, M1.1 host provisioning cannot complete WSL2 boot verification and must report that prerequisite honestly.

## Security & Reproducibility Impact

- All builds run under unprivileged user `furbuild` (never root) with optional rootless Podman user namespaces.
- Host Windows drives are not modified during target filesystem assembly.

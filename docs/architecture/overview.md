# Furrbyte Linux — Architecture Overview

**Version:** 0.1 (M1.0 Engineering Foundation)  
**Repository:** `Furrbyte/FurrbyteOS`  
**Target Architecture:** `x86_64` (initial)

---

## 1. Purpose and Scope

Furrbyte Linux is an independent, source-based `x86_64` Linux distribution engineered from upstream open-source components using a controlled Linux From Scratch (LFS 13.0-systemd aligned) methodology.

Furrbyte is **not** a derivative of Debian, Ubuntu, Arch, or Fedora, nor is it a repackaged prebuilt root filesystem. Independence is established by owning the build engine, source manifests, build recipes, package format (`furpkg` / `.fur`), signed repository infrastructure, system configuration, and security baseline.

> [!IMPORTANT]
> **M1 Scope Boundary:** The current milestone (`M1 — Bootstrap`) produces a minimal UEFI-bootable console Linux system to prove self-hosted, reproducible source assembly. M1 does **not** constitute an OPSEC-hardened workstation; MAC enforcement, LUKS2 disk encryption, privacy profiles, and KDE Plasma 6 belong to later milestones (`M5`–`M7`).

---

## 2. Seven-Subsystem Architecture

```text
+-------------------------------------------------------------------------+
| Furrbyte Desktop (M7)                                                   |
|   KDE Plasma 6 · Wayland · Qt 6 · SDDM · PipeWire · Furrbyte Theme      |
+-------------------------------------------------------------------------+
| Furrbyte System Services (M1 / M6)                                      |
|   systemd 259.1 · D-Bus · NetworkManager · PipeWire                     |
+-----------------------------------+-------------------------------------+
| Furrbyte Core (M1)                | Furrbyte Security & Privacy (M5/M6) |
|   Linux 6.18.10 LTS · glibc 2.43  |   Kernel Hardening · MAC · Seccomp  |
|   GCC 15.2.0 · Binutils 2.46.0    |   LUKS2 · Everyday/Privacy/Isolated |
+-----------------------------------+-------------------------------------+
| Furrbyte Packages (M3 / M4)                                             |
|   furpkg · furbuild · furrepo · furverify · .fur (Zstd) · Ed25519 repos |
+-------------------------------------------------------------------------+
| Furrbyte Build (M1 / M2)                                                |
|   furrbyte_build · External Workspace · Source Manifests · CI/CD        |
+-------------------------------------------------------------------------+
| Hardware & Boot Infrastructure (M1 / M8 / M9)                           |
|   UEFI · GPT · GRUB 2.14 · QEMU/OVMF · Btrfs/LUKS2 Installer · Live ISO |
+-------------------------------------------------------------------------+
```

---

## 3. Fixed Architectural Decisions

These decisions are documented in [`docs/architecture/design-decisions/`](design-decisions/README.md) and require explicit ADR approval to change:

- **Base Stack:** `x86_64`, GNU Binutils `2.46.0`, GCC `15.2.0`, glibc `2.43`, Linux upstream kernel `6.18.10` LTS, `systemd` `259.1`, Bash `5.3`, GNU Coreutils `9.10`.
- **Boot:** UEFI + GPT + GRUB `2.14` (`x86_64-efi`).
- **Desktop (M7):** Upstream KDE Plasma 6 on Wayland, Qt 6, SDDM, NetworkManager, PipeWire.
- **Storage (M5/M8):** GPT, UEFI, LUKS2 encryption, Btrfs filesystem.
- **Package Management (M3/M4):** Native `furpkg` ecosystem using `.fur` archives (Zstandard) and Ed25519-signed repository metadata. No silent substitution with `apt`, `pacman`, or `dnf`.

---

## 4. Trust Boundaries & Pipeline Flow

1. **Upstream Ingestion Boundary:** Sources are declared in [`bootstrap/manifests/sources.lock`](../../bootstrap/manifests/sources.lock) with HTTPS URLs, pinned versions, and cryptographic hashes/signatures. Unverified sources must never enter the build workspace.
2. **Build Host Isolation Boundary:** All builds run in an external `FURRBYTE_WORKSPACE` outside Git and away from host OS directories, under an unprivileged UID with a sanitized `env -i` environment.
3. **Target Rootfs & Image Boundary:** Compiled target binaries link exclusively against the target `glibc` sysroot — never host shared libraries. Disk images are assembled rootlessly (`sfdisk`, `mkfs.vfat`, `mtools`, `mke2fs -d`).
4. **Boot & Runtime Verification Boundary:** Generated UEFI images are executed in QEMU/OVMF and tested for PID 1 `systemd`, login console, unprivileged login, and clean boot logs.

---

## 5. Engineering Principles & Team Roles

1. Correctness before speed; reproducibility before convenience; security before unnecessary features.
2. Modular architecture with small, independently testable changes.
3. No fabricated test results, silent fallbacks, or placeholder implementations presented as finished.
4. No destructive host modifications and no secrets in Git.

### Engineering Role Separation

| Role | Responsibility & Boundaries |
| --- | --- |
| **Lead Architect** | Architecture, ADRs, milestone planning, PR review; does not override fixed decisions unilaterally. |
| **Build Engineer** | LFS bootstrap, cross-toolchain, build engine, isolated workspace execution. |
| **Package Engineer** | `furpkg`, `furbuild`, `furrepo`, `furverify`, `.fur` format, and repository metadata specs. |
| **Security Engineer** | Threat modeling, verification gates, MAC/sandboxing/LUKS2 design, security audits. |
| **QA Engineer** | Unit, integration, boot, and reproducibility tests; never weakens assertions to force a pass. |

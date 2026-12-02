# Furrbyte Linux (`Furrbyte/FurrbyteOS`)

**Furrbyte Linux** is an independent, source-based `x86_64` Linux distribution built from upstream sources using a controlled Linux From Scratch (LFS 13.0-systemd aligned) bootstrap methodology.

> [!IMPORTANT]
> **Verified Project Status (M1 — Bootstrap Complete; Developer Alpha Pending):**
> Furrbyte Linux has completed **Milestone M1 (Bootstrap, M1.0–M1.6)**: all 70 pinned LFS 13.0-systemd sources verified (55 OpenPGP signatures + 70 SHA-256 checksums), cross-toolchain and Stage 1–3 userland compiled unprivileged in a rootless user/mount-namespace chroot, Linux `6.18.10-furrbyte` built, rootless GPT/FAT32/ext4 UEFI image assembled (`furrbyte-m1-x86_64.img`), and automated QEMU/OVMF+KVM boot, `systemd` PID 1, `furuser` login, `systemctl reboot`, and `systemctl poweroff` verified (`10/10 PASS`).
>
> **Do not treat M1 artifacts as a daily-driver or OPSEC workstation.** M1 is a minimal UEFI serial/console Linux system only. Automated build cache (`M2`), native `furpkg` package manager (`M3`), signed package repository (`M4`), kernel hardening/MAC/LUKS2 (`M5`), networking/privacy profiles (`M6`), KDE Plasma 6 (`M7`), installer (`M8`), and Live ISO (`M9`) remain **planned / not implemented yet**.

---

## Fixed Architectural Decisions

| Area | Decision |
| --- | --- |
| Distribution Base | Independent source-based Linux (`x86_64`), LFS 13.0-systemd aligned methodology |
| Core Toolchain & Init | GNU Binutils `2.46.0`, GCC `15.2.0`, glibc `2.43`, Linux `6.18.10` LTS, systemd `259.1`, Bash `5.3`, GNU Coreutils `9.10` |
| Boot Infrastructure | UEFI + GPT + GRUB `2.14` (`x86_64-efi`) |
| Package Management *(M3+)* | Native `furpkg` ecosystem (`.fur` Zstandard-compressed packages, Ed25519 signed repositories) |
| Security & Storage *(M5/M8)* | LUKS2 + Btrfs target layout, MAC (SELinux/AppArmor TBD), sandboxing, verified updates |
| Desktop *(M7)* | KDE Plasma 6 + Wayland + Qt 6 + SDDM |

---

## Repository Structure (`Furrbyte/FurrbyteOS` Monorepo)

| Directory | Purpose | Status |
| --- | --- | --- |
| [`bootstrap/`](bootstrap/README.md) | LFS 13.0-systemd Stage 0–4 recipes, host/chroot/boot scripts, `sources.lock`, keyrings | **Implemented & Tested (M1)** |
| [`build/`](build/README.md) | `furrbyte_build` Python stdlib engine, 99-step M1 DAG (`m1-build-plan.toml`), validation scripts | **Implemented & Tested (M1)**; M2 cache/CI planned |
| [`docs/`](docs/architecture/overview.md) | Architecture specs, ADRs (`ADR-0001`–`ADR-0006`), threat model, packaging specs, M1 plans | **Implemented (M1)** |
| [`tests/`](tests/README.md) | Unit, CLI integration, and QEMU/OVMF+KVM boot verification suites (`verify_qemu_boot.py`) | **Implemented & Tested (M1)**; M2+/security suites planned |
| [`system/`](system/README.md) | Deterministic M1 kernel config fragment (`system/kernel/m1-x86_64.config`); full policies later | **Partially implemented (M1)** |
| [`packages/`](packages/README.md) | Native build recipes (core, system, security, networking, desktop, dev, apps) | Planned (M2/M3) |
| [`package-manager/`](package-manager/README.md) | `furpkg`, `furbuild`, `furrepo`, `furverify`, `libfur` | Planned (M3/M4) |
| [`security/`](security/README.md) | Kernel hardening, MAC policies, sandboxing, encryption, firewall, profiles | Planned (M5) |
| [`privacy/`](privacy/README.md) | Network, DNS, application isolation, Everyday/Privacy/Isolated profiles | Planned (M6) |
| [`desktop/`](desktop/README.md) | KDE Plasma 6 integration, themes, branding, default apps/settings | Planned (M7) |
| [`installer/`](installer/README.md) | UEFI/GPT/LUKS2/Btrfs installer backend and frontend | Planned (M8) |
| [`iso/`](iso/README.md) | Live ISO profiles, boot configs, assembly scripts | Planned (M9) |
| [`infrastructure/`](infrastructure/README.md) | CI, signing workflows, repository server, release engineering | Planned (M2/M4/M10) |
| [`branding/`](branding/README.md) | Logo, mascot, icons, wallpapers, brand guidelines | Planned (M7+) |
| `.github/` | CI workflows (`pytest`, `manifest-check`, shell syntax & LF checks), PR/issue templates | **Implemented** |

---

## Quickstart (M1 Engineering & Bootstrap Commands)

All Python engine tooling uses the Python 3.11+ standard library only (zero external runtime dependencies).

### 1. Automated Tests & Manifest Validation (Windows / Linux / CI)

```bash
python -m pytest -v
PYTHONPATH=build/engine python -m furrbyte_build manifest-check --require-all-pinned --print-order
```

### 2. Full Linux Build & Verification Flow (`furbuild` inside WSL2 Debian 13 ext4 Workspace)

```bash
WS=/home/furbuild/furrbyte-workspace

# M1.1 host readiness & fail-closed source verification
./bootstrap/scripts/prepare-host.sh --workspace "$WS"
./bootstrap/scripts/verify-sources.sh --sources-dir "$WS/sources" --verify-signatures

# Stage 0 cross-toolchain (5 steps) + Stage 1 temp tools (17 steps)
./bootstrap/scripts/build-toolchain.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-toolchain.sh --workspace "$WS"
./bootstrap/scripts/build-temp-tools.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-temp-tools.sh --workspace "$WS"

# Stage 2 rootless user/mount-namespace chroot temp tools (6 steps + /tools cleanup)
./bootstrap/scripts/verify-chroot-env.sh --workspace "$WS"
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage2
./bootstrap/scripts/build-stage2.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage2-post-cleanup

# Stage 3 native base system (68 LFS Ch. 8 packages) & audit
./bootstrap/scripts/build-base-system.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-base-system.sh --workspace "$WS"
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage3

# Stage 4 Linux 6.18.10 kernel, rootfs config, UEFI GPT image & M1.6 QEMU/OVMF+KVM boot verification
./bootstrap/scripts/build-image.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-boot.sh --workspace "$WS"
```

---

## Documentation Index

- [Architecture Overview](docs/architecture/overview.md)
- [Boot Process Architecture](docs/architecture/boot-process.md)
- [System Components Inventory](docs/architecture/system-components.md)
- [Architecture Decision Records (ADRs)](docs/architecture/design-decisions/README.md)
- [Unresolved Architectural Questions](docs/architecture/unresolved-questions.md)
- [M1 Implementation Plan](docs/development/m1-implementation-plan.md)
- [Build Environment & Workspace Isolation](docs/development/build-environment.md)
- [Developer Build Guide](docs/development/build-guide.md)
- [Project Roadmap](docs/development/roadmap.md)
- [Current Status Matrix](docs/development/current-status.md)
- [Security Threat Model](docs/security/threat-model.md)

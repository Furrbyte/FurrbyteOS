# Furrbyte Linux (`Furrbyte/FurrbyteOS`)

**Furrbyte Linux** is an independent, source-based `x86_64` Linux distribution built from upstream sources using a controlled Linux From Scratch (LFS 13.0-systemd aligned) bootstrap methodology.

> [!IMPORTANT]
> **Developer Beta 1 is available as a reproducible Live ISO (`furrbyte-developer-beta1-x86_64.iso`).** It boots via UEFI (including direct `.iso` booting from Ventoy exFAT/NTFS/FAT32 USB partitions) directly into KDE Plasma 6.7.6 Wayland (Live autologin as `furuser` without login/lock/installer password barriers, while the installed OS enforces SDDM login & KDE Polkit admin auth) on Linux `6.18.66-4` LTS (with clean boxed LUKS2 unlock prompt in `initramfs`) with **Mozilla Firefox `161.0.1-2`**, **KDE Discover `6.7.6` + Flatpak `1.16.0` + Flathub + XDG Desktop Portals (KDE)**, real setuid **`sudo 1.9.17p1-1`** (`%wheel`), global colored `user@hostname` Bash prompt (`bash 5.3-2` + `/etc/bashrc`), full laptop/PC hardware enablement (`linux-firmware 20261124`, `sof-bin 2026.09.2`, `alsa-ucm-conf 1.2.13`, Intel/AMD LPSS/GPIO touchpad drivers, `upower`, `power-profiles-daemon`, `bluedevil` + PipeWire BlueZ5/V4L2, `udisks2` + `exfatprogs`), an upgraded 4-step EN/RU Qt/KDE Polkit installer (`furrbyte-installer-ui 0.2.0-11`, unprivileged `lsblk`/`udev` disk inspection + live `furuser` cleanup on custom user) supporting whole-disk and **dual-boot alongside Windows**, `apt`-style `furpkg 0.1.0-8` with live progress bars & HTTPS (`https://repo.furrbyte.org`) + Software Center **Update System** (`0.1.0-4`), and **`360`** embedded signed `.fur` packages (`369` on the live signed HTTPS TUF mirror `https://repo.furrbyte.org` `v56`, including optional `htop`/`btop`/`fastfetch`, **`nvidia-open`/`nvidia`/`nvidia-utils 580.196.11`**, and **`furrbyte-amneziawg`/`amneziawg-tools`/`amneziawg-go`**) verified across four QEMU E2E suites (**52/52 PASS**: `12/12` Dual-Boot/unprivileged/custom-user/`sudo`, `5/5` Ventoy USB ISO-file boot, `19/19` GUI Polkit/Laptop/Flatpak/Discover/Firefox/APT-`furpkg`, and `16/16` Wipe-Disk Live Install + HTTPS TUF). See [furrbyte.org](https://furrbyte.org), [docs.furrbyte.org](https://docs.furrbyte.org), the [Live ISO guide](iso/README.md), [installer guide](installer/README.md), [package manager](package-manager/README.md), [security review](docs/security/alpha-security-review.md), and [project status](docs/development/current-status.md).

---

Download the Developer Beta 1 ISO, SHA-256 checksum and SPDX package inventory from the [official release directory](https://downloads.furrbyte.org/releases/beta1/). The [GitHub pre-release](https://github.com/Furrbyte/FurrbyteOS/releases/tag/developer-beta1) also offers the ISO in three archive volumes.

For VMware Workstation, use the [VMware fix release](https://github.com/Furrbyte/FurrbyteOS/releases/tag/developer-beta1-vmware-fix) for LSI Logic SCSI disk detection and a visible Wayland cursor.

The current native repository is at TUF v65. The [everyday software guide](docs/development/daily-use.md) covers the searchable Software Center, optional desktop tools, office and media applications, and the Beta 1 desktop checks on an installed QEMU guest.

## Fixed Architectural Decisions

| Area | Decision |
| --- | --- |
| Distribution Base | Independent source-based Linux (`x86_64`), LFS 13.0-systemd aligned methodology |
| Core Toolchain & Init | GNU Binutils `2.46.0`, GCC `15.2.0`, glibc `2.43`, Linux `6.18.66` LTS, systemd `259.1`, Bash `5.3`, GNU Coreutils `9.10` |
| Target Rust Toolchain *(M2 -> M3)* | `rustc 1.93.1` + `cargo 1.93.1` (offline bootstrap from `stage0 1.92.0`, [ADR-0007](docs/architecture/design-decisions/ADR-0007-implementation-stack-and-rust-for-furpkg.md) core stack Accepted) |
| Boot Infrastructure | UEFI + GPT + GRUB `2.14` (`x86_64-efi`) |
| Package Management *(M3+)* | Native `furpkg` ecosystem (`.fur` Zstandard-compressed packages, Ed25519 signed repositories) |
| Security & Storage *(M5/M8)* | LUKS2 + Btrfs target layout, AppArmor, nftables, signed TUF repository |
| Desktop *(M7)* | KDE Plasma 6 + Wayland + Qt 6 + SDDM |

---

## Repository Structure (`Furrbyte/FurrbyteOS` Monorepo)

| Directory | Purpose | Status |
| --- | --- | --- |
| [`bootstrap/`](bootstrap/README.md) | LFS 13.0-systemd Stage 0–4 recipes, `sources.lock`, `test-sources.lock`, `rust-sources.lock`, keyrings, host/chroot/boot scripts | **Implemented & Tested (M1 + Rust `1.93.1` Bootstrap)** |
| [`build/`](build/README.md) | `furrbyte_build` Python stdlib engine (99-step M1 DAG + minimal M2 sandbox/cache builder `m2_builder.py`), validation & package build wrappers | **Implemented & Tested (M1 + M2 MVP)**; full M2 DAG & CI runners planned |
| [`docs/`](docs/architecture/overview.md) | Architecture specs, ADRs (`ADR-0001`–`ADR-0007`), threat model, packaging specs, M1 audit & plans | **Implemented** |
| [`tests/`](tests/README.md) | Unit, CLI integration, QEMU/OVMF+KVM boot & audit runners (`verify_qemu_boot.py`, `run_qemu_audit.py`), and vendored `tests/rust-smoke/` | **Implemented & Tested (M1 + M2 Smoke)**; security suites planned |
| [`system/`](system/README.md) | Deterministic M1 kernel config fragment (`system/kernel/m1-x86_64.config`); full policies later | **Partially implemented (M1)** |
| [`packages/`](packages/README.md) | Declarative package recipes (`recipe.toml` + `build.sh`); `packages/core/gzip/` verified in M2 MVP | **Partially implemented (`gzip` MVP Tested)**; full package catalog planned |
| [`package-manager/`](package-manager/README.md) | `furpkg`, `furrepo`, `libfur`, and the Qt software center | `apt`-style `update`/`upgrade`/`install <pkg>` with live progress bars & HTTPS (`https://repo.furrbyte.org`, TUF `v56`, `369` pkgs) + Software Center **Update System** tested (`12/12` Rust tests, QEMU E2E) |
| [`security/`](security/README.md) | Kernel hardening, AppArmor, encryption, firewall, profiles | Alpha baseline tested (M5) |
| [`privacy/`](privacy/README.md) | Network, DNS, Everyday/Privacy/Isolated profiles | Alpha networking and profiles tested (M6) |
| [`desktop/`](desktop/README.md) | KDE Plasma 6, Wayland, SDDM, Firefox default config, panel launcher update, desktop apps | Plasma `6.7.6` Wayland + Discover/Flatpak/Flathub/Portals + Firefox `161.0.1-2` + Software Center verified in QEMU |
| [`installer/`](installer/README.md) | UEFI/GPT/LUKS2/Btrfs installer backend (`libfurinstall`), 4-step EN/RU Qt/QML wizard, dual-console askpass & Ventoy initramfs | CLI, GUI wizard, whole-disk, and dual-boot alongside Windows verified in QEMU (`8/8` Rust unit tests, `52/52` E2E checks) |
| [`iso/`](iso/README.md) | Live ISO assembly, Live autologin overrides, and boot/install instructions | Deterministic Developer Beta 1 image verified (`49ff84c2...`, `360` signed `.fur` archives, M9/Beta1) |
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
- [M1 Targeted Test Audit](docs/development/m1-test-audit.md)
- [Build Environment & Workspace Isolation](docs/development/build-environment.md)
- [Developer Build Guide](docs/development/build-guide.md)
- [Project Roadmap](docs/development/roadmap.md)
- [Current Status Matrix](docs/development/current-status.md)
- [Security Threat Model](docs/security/threat-model.md)

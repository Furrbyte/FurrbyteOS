# Furrbyte Linux (`Furrbyte/FurrbyteOS`)

**Furrbyte Linux** is an independent, source-based `x86_64` Linux distribution built from upstream sources using a controlled Linux From Scratch (LFS 13.0-systemd aligned) bootstrap methodology.

> [!IMPORTANT]
> **Honest Project Status (M1.0 — Engineering Foundation):**
> Furrbyte Linux is currently in **Milestone M1.0 (Engineering Foundation)**. Host validation, workspace isolation enforcement, manifest DAG validation, and fail-closed source verification tooling are implemented and tested.
>
> **Do not treat M1 artifacts as an OPSEC workstation.** Kernel compilation, cross-toolchain compilation, rootfs generation, `furpkg`, security hardening (MAC/LUKS2/sandboxing), privacy profiles, KDE Plasma 6, and the installer are **not implemented yet**.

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
| [`bootstrap/`](bootstrap/README.md) | LFS-style cross-toolchain specs, host/source entrypoints, `sources.lock` | Partially implemented |
| [`build/`](build/README.md) | `furrbyte_build` engine, M1 dependency DAG (`m1-build-plan.toml`), wrappers | Partially implemented |
| [`docs/`](docs/architecture/overview.md) | Architecture specs, ADRs, security threat model, packaging specs, M1 plan | Implemented (M1.0) |
| [`tests/`](tests/README.md) | Unit, integration, boot, security, and reproducibility test suites | Partially implemented |
| [`packages/`](packages/README.md) | Native build recipes (core, system, security, networking, desktop, dev, apps) | Planned |
| [`package-manager/`](package-manager/README.md) | `furpkg`, `furbuild`, `furrepo`, `furverify`, `libfur` | Planned |
| [`system/`](system/README.md) | Kernel configs, init/systemd units, boot configs, filesystem layout | Planned |
| [`security/`](security/README.md) | Kernel hardening, MAC policies, sandboxing, encryption, firewall, profiles | Planned |
| [`privacy/`](privacy/README.md) | Network, DNS, application isolation, Everyday/Privacy/Isolated profiles | Planned |
| [`desktop/`](desktop/README.md) | KDE Plasma 6 integration, themes, branding, default apps/settings | Planned |
| [`installer/`](installer/README.md) | UEFI/GPT/LUKS2/Btrfs installer backend and frontend | Planned |
| [`iso/`](iso/README.md) | Live ISO profiles, boot configs, assembly scripts | Planned |
| [`infrastructure/`](infrastructure/README.md) | CI, signing workflows, repository server, release engineering | Planned |
| [`branding/`](branding/README.md) | Logo, mascot, icons, wallpapers, brand guidelines | Planned |
| `.github/` | CI workflows, PR template, issue templates | Implemented (CI baseline) |

---

## Quickstart (Current M1.0 Tooling)

All Python tooling uses the Python 3.11+ standard library only (zero external runtime dependencies).

### 1. Run the Automated Test Suite

```bash
python -m pytest -v
```

### 2. Validate `sources.lock` and the M1 Build DAG

```bash
PYTHONPATH=build/engine python -m furrbyte_build manifest-check --print-order
```

### 3. Check Host Build Readiness

```bash
PYTHONPATH=build/engine python -m furrbyte_build host-check
```

> Note: Running `host-check` on Windows intentionally exits non-zero (`2`) and reports missing Linux build prerequisites. Actual M1 compilation requires an `x86_64` Linux build host; see [`docs/development/build-guide.md`](docs/development/build-guide.md).

### 4. Validate and Initialize an Isolated External Workspace

```bash
PYTHONPATH=build/engine python -m furrbyte_build workspace-check --workspace /path/outside/repo --init
```

### 5. Verify Downloaded Upstream Sources (Fail-Closed)

```bash
PYTHONPATH=build/engine python -m furrbyte_build verify-sources --sources-dir /path/to/workspace/sources --verify-signatures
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

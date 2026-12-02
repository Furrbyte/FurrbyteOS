# Unresolved Architectural Questions

This register captures architectural and engineering decisions intentionally left open during M1.0 so they are resolved systematically with ADRs rather than guessed implicitly.

---

## Q1: Linux Build Host Provisioning from Windows 11 Pro

- **Status:** **Resolved by [ADR-0005](design-decisions/ADR-0005-wsl2-debian-podman-build-host.md)** (M1.1)
- **Decision:** Use `WSL2 (Debian)` stored on NVMe `E:\FurrbyteLinux\wsl` (with swap on `E:`) strictly as an unprivileged LFS build host, paired with rootless `podman` for secondary isolation. Active build workspaces reside inside WSL2 ext4 (`/home/furbuild/furrbyte-workspace`), never on NTFS `/mnt/*`. Requires Windows Hypervisor active at boot.

## Q2: M1 Initramfs vs. Built-in Kernel Drivers

- **Target Decision Milestone:** M1.4 / M1.5
- **Context:** M1 boots an unencrypted ext4 rootfs in QEMU/OVMF, whereas M5/M8 require unlocking LUKS2 + Btrfs via early userspace.
- **Options:**
  1. **M1 Built-in Drivers (`=y`) without initramfs:** Simpler M1 root mount (`root=PARTUUID=...`), fewer failure points, faster M1 verification; introduce initramfs in M5.
  2. **Early `systemd` initramfs / dracut-free generator in M1:** Establishes unified boot pipeline early at the cost of extra M1 build complexity.

## Q3: Primary Mandatory Access Control (MAC) Mechanism

- **Target Decision Milestone:** M5 — Security Core
- **Context:** Fixed architecture requires MAC without maintaining two conflicting policy frameworks simultaneously.
- **Options:**
  1. **AppArmor:** Path-based profiles, lower initial policy authoring complexity for desktop/sandboxed apps.
  2. **SELinux:** Label-based multi-category security (MCS), finer-grained confinement of system daemons and systemd services, steeper policy maintenance cost.
- **Requirement:** Evaluate real KDE Plasma 6 + Wayland + sandboxed application policy scenarios before finalizing.

## Q4: Implementation Language for `furpkg` / `furbuild` / `furverify`

- **Status:** **Resolved by [ADR-0007](design-decisions/ADR-0007-implementation-stack-and-rust-for-furpkg.md)** (Core Stack Accepted; SQLite FS transaction protocol, KDE GUI IPC, and M8 installer backend remain **Open**)
- **Accepted Decision:**
  - **`furpkg`, `libfur`, `furrepo`:** **Rust** (`1.93.1` bootstrapped offline from pinned `stage0 1.92.0`, `Cargo.lock` + external `cargo vendor` cache, `--frozen --offline` build verified in live Furrbyte QEMU).
  - **`furrbyte_build`:** **Python 3** (existing tested orchestrator) + Bash/TOML recipes.
- **Open Sub-Decisions (M3 / M7 / M8):**
  - **Installed State DB & FS Atomicity:** Proposed **SQLite** paired with an atomic FS install/recovery protocol (protocol specification deferred to M3).
  - **KDE Desktop UIs & Installer:** Proposed **Qt 6 / QML / Kirigami** + thin C++ layer + Rust backend (IPC protocol and M8 installer backend deferred to M7/M8).
- **Historical Context:** `furrbyte_build` M1.0 bootstrap tooling is written in stdlib Python (`3.11+`) for zero-dependency portability during early bootstrap. Target `furpkg` runs on the final OS and performs cryptographic verification, archive extraction, atomic filesystem transactions, and dependency solving.
- **Options:**
  1. **Rust:** Memory safety, native static/single-binary deployment (no runtime interpreter dependency in minimal base images), mature `ed25519-dalek` / `zstd` / `sha2` crates (note: requires bootstrapping `rustc`/`cargo` in M2/M3).
  2. **C / C++:** Zero extra toolchain beyond GCC, higher memory-safety risk in archive/network parsers.
  3. **Python Engine Prototype -> Rust Production:** Rapid M2 recipe orchestration in Python while migrating `furpkg`/`furverify` core to Rust in M3.

## Q5: Atomic Updates and Rollback Architecture

- **Target Decision Milestone:** M3 / M5 / M8
- **Context:** Updates must be atomic and recoverable after interrupted installations or broken upgrades.
- **Options:**
  1. **`furpkg` transactional staging + Btrfs snapshots + GRUB boot-entry fallback:** Pairs filesystem-level rollback with package journal recovery.
  2. **A/B immutable root partitions (`systemd-sysupdate` style):** Strong immutability, higher storage overhead and less flexible source-package workflow.

## Q6: Per-Component Licensing Policy

- **Target Decision Milestone:** M2
- **Context:** Upstream Linux kernel (`GPL-2.0-only`) and GNU/KDE components use varied licenses (`GPL-2.0-or-later`, `GPL-3.0-or-later`, `LGPL`, `MIT`, `Apache-2.0`). Own userspace tools (`furpkg`, `furbuild`, docs) do not automatically need `GPL-2.0-only`.
- **Options:** Dual/permissive (`MIT`/`Apache-2.0`) for `furpkg` libraries and build engine vs copyleft (`GPL-3.0-or-later`) for distribution tools; `CC-BY-SA-4.0` or `MIT` for documentation. Must verify compatibility per component.

## Q7: Cryptographic Trust Bootstrap & Upstream Keyring Maintenance

- **Status:** **Resolved by [ADR-0006](design-decisions/ADR-0006-unsigned-source-verification-policy.md)** (M1.1)
- **Decision:** GPG-signed archives pin exact 40-char `gpg_fingerprint` values verified against audited `.asc` keys in `bootstrap/manifests/keyrings/`. Unsigned archives (`signature_type = "none"`) require documented alternative provenance (`pypi-api-sha256`, `cpan-sha256`, `upstream-cross-verified` against official release metadata/independent distro manifests, or `manual-diff-audit`) recorded per entry in `sources.lock`.

## Q8: Linux Kernel Configuration Strategy

- **Target Decision Milestone:** M1.4 / M5
- **Context:** M1 requires fast, deterministic QEMU/OVMF boot, while M5 requires Kernel Self Protection Project (KSPP) hardening and M7 requires broad desktop hardware support.
- **Options:** Layered Kconfig fragments (`base-virt.fragment` for M1, `hardware-desktop.fragment` for M7, `kspp-hardening.fragment` for M5) merged deterministically via `merge_config.sh`.

## Q9: Upstream Test Suite Execution Policy Inside M1 Chroot

- **Target Decision Milestone:** M1.3
- **Context:** Running the full upstream GCC, Binutils, and glibc test suites in LFS takes many hours and has known host/kernel-dependent expected failures.
- **Options:** Fast toolchain sanity checks (`dummy.c` linker/readelf checks) + targeted smoke tests in M1, reserving full GCC/glibc regression runs for dedicated M2 CI jobs.

## Q10: Repository Naming Alignment (`Furrbyte/FurrbyteOS` vs `furrbyte-linux`)

- **Target Decision Milestone:** M1.1
- **Context:** The original blueprint refers to `furrbyte/furrbyte-linux` while the initialized GitHub remote is `https://github.com/Furrbyte/FurrbyteOS`.
- **Decision Needed:** Confirm whether `Furrbyte/FurrbyteOS` remains the canonical repository name across docs, manifests, and `/etc/os-release` (`ID=furrbyte`), updating references consistently.

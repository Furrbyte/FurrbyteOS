# Architecture Decision Records (ADRs)

All significant architectural and security decisions in Furrbyte Linux are documented as numbered ADRs in this directory.

## Index

| ID | Title | Status | Summary |
| --- | --- | --- | --- |
| [ADR-0001](ADR-0001-monorepo-and-lfs-bootstrap.md) | Monorepo Layout and LFS-Aligned Source Bootstrap | Accepted | Single `Furrbyte/FurrbyteOS` monorepo; LFS 13.0-systemd clean-room source bootstrap |
| [ADR-0002](ADR-0002-glibc-systemd-uefi-baseline.md) | Core Runtime Baseline (`glibc`, `systemd`, `GRUB UEFI`) | Accepted | `x86_64`, GCC 15.2.0, Binutils 2.46.0, glibc 2.43, Linux 6.18.10 LTS, systemd 259.1, GRUB 2.14 |
| [ADR-0003](ADR-0003-workspace-isolation-and-build-safety.md) | Workspace Isolation and Host Build Safety | Accepted | External `FURRBYTE_WORKSPACE`, no host root execution, rootless image assembly, Linux build host |
| [ADR-0004](ADR-0004-source-supply-chain-verification.md) | Source Supply-Chain Verification Policy | Accepted | Reject MD5; require HTTPS, pinned SHA-256, and isolated `GNUPGHOME` GPG signature checks |
| [ADR-0005](ADR-0005-wsl2-debian-podman-build-host.md) | WSL2 Debian + Rootless Podman Build Host on NVMe `E:` | Accepted | `WSL2 (Debian)` on `E:\FurrbyteLinux\wsl`, native ext4 workspace, rootless Podman |
| [ADR-0006](ADR-0006-unsigned-source-verification-policy.md) | Unsigned Source Verification and Provenance Policy | Accepted | Per-entry `provenance_*` & `gpg_fingerprint` pinning; approved alternative checks for unsigned upstreams |
| [ADR-0007](ADR-0007-implementation-stack-and-rust-for-furpkg.md) | Implementation Stack and Rust for `furpkg` | Accepted (Core Stack) | Keep `furrbyte_build` on Python 3; accept Rust (`1.93.1` offline bootstrap verified) for `libfur`/`furpkg`/`furrepo`; SQLite FS protocol, Qt 6 GUI IPC & installer backend remain Open |
| [ADR-0008](ADR-0008-furpkg-format-state-store-and-fs-transactions.md) | `.fur` v1 Format, SQLite State Store & FS Transactions | Accepted (M3 Experimental) | Canonical `.fur` v1 (`tar.zst` + `.FURINFO.toml` + `.FURFILES.sha256` + Ed25519), bundled SQLite `state.db`, `flock` + two-phase WAL FS journal & deterministic `recover` |
| [ADR-0009](ADR-0009-tuf-signed-repository-and-furrepo.md) | Signed Repository Protocol (TUF v1.0.31) & `furrepo` | Accepted (M4) | TUF v1.0.31 (`root`/`targets`/`snapshot`/`timestamp`) via `olpc-cjson` + `ed25519-dalek` + `sha2`, atomic publish, root rotation, controllable test clock |
| [ADR-0010](ADR-0010-apparmor-mac-and-security-core.md) | AppArmor MAC, `nftables` Firewall & M5 Security Core | Accepted (M5) | Adopt AppArmor + Yama + Landlock + KSPP sysctl + `nftables` default-deny firewall + systemd hardening; honest Developer Alpha bounds |
| [ADR-0011](ADR-0011-installer-luks2-btrfs-and-device-safety.md) | Rust Installer Backend, LUKS2 + Btrfs Layout & Device Safety | Accepted (M8) | Fail-closed target block-device verification (canonical path, unmounted, serial, exact size), GPT+ESP+LUKS2+Btrfs (`@`/`@home`/`@var-log`/`@snapshots`), unified initramfs & Qt6/QML UI |

---

## ADR Template

```markdown
# ADR-XXXX: <Short Decision Title>

- **Status:** Proposed | Accepted | Superseded by ADR-YYYY
- **Date:** YYYY-MM-DD
- **Milestone:** M1 | M2 | ...

## Context
## Decision
## Consequences
## Security & Reproducibility Impact
```

# Bootstrap Subsystem (`bootstrap/`)

**Target Milestone:** M1 — Bootstrap  
**Status:** Partially implemented

## Responsibility

Owns the LFS 13.0-systemd-aligned cross-toolchain bootstrap specification, host validation entrypoints, source verification entrypoints, and pinned upstream source manifest (`bootstrap/manifests/sources.lock`).

## Implemented

- `bootstrap/manifests/sources.lock` — 70 M1 upstream source entries (pinned versions and HTTPS URLs; SHA-256 verification status honestly marked `pending-pin`).
- `bootstrap/manifests/keyrings/README.md` — Trust anchor policy for upstream public signing keys.
- `bootstrap/scripts/prepare-host.sh` and `bootstrap/scripts/verify-sources.sh` — Hardened POSIX/Bash wrappers delegating to `furrbyte_build`.

## Not Implemented (Planned for M1.1 / M1.2)

- Cross-toolchain build recipes under `bootstrap/toolchain/{binutils,gcc,glibc}`.
- `bootstrap/scripts/build-toolchain.sh` and `bootstrap/scripts/verify-toolchain.sh`.
- Audited upstream public GPG keys (`*.asc`) under `bootstrap/manifests/keyrings/`.

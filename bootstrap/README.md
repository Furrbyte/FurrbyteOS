# Bootstrap Subsystem (`bootstrap/`)

**Target Milestone:** M1 — Bootstrap  
**Status:** Implemented & Tested (`M1.0`–`M1.6` complete)

## Responsibility

Owns the LFS 13.0-systemd-aligned bootstrap recipes (`Stage 0`–`Stage 4`), host/source/chroot/compiler/image/boot validation entrypoints, pinned upstream source manifest (`bootstrap/manifests/sources.lock`), and audited upstream OpenPGP public keyrings (`bootstrap/manifests/keyrings/*.asc`).

## Implemented

- `bootstrap/manifests/sources.lock` — 70 M1 upstream source entries (pinned versions, HTTPS URLs, SHA-256 digests, GPG/provenance metadata).
- `bootstrap/manifests/keyrings/{kernel-org,gnu-maintainers,upstream-releases}.asc` — 48 audited upstream primary OpenPGP public keys (zero private keys).
- `bootstrap/recipes/{stage0,stage1,stage2,stage3,stage4}/` — deterministic phase-structured build recipes (`extract`, `configure`, `build`, `install`, `post`, optional Stage 3 `upstream-test`) covering all 99 M1 DAG steps across 5 stages.
- `bootstrap/scripts/` — hardened POSIX/Bash wrappers delegating to `furrbyte_build` and `tests/boot/verify_qemu_boot.py`:
  - `provision-wsl-debian.sh`, `prepare-host.sh`, `verify-sources.sh`
  - `build-toolchain.sh`, `verify-toolchain.sh` (`--stage1-compat` supported)
  - `build-temp-tools.sh`, `verify-temp-tools.sh`
  - `verify-chroot-env.sh`, `verify-native-compiler.sh`, `build-stage2.sh`
  - `build-base-system.sh`, `verify-base-system.sh`
  - `build-image.sh`, `verify-boot.sh`

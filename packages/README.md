# Packages (`packages/`)

**Target Milestones:** M2 — Build Infrastructure / M3 — `.fur` Packaging  
**Status:** Partially implemented & Tested (minimal M2 recipe format demonstrated on `packages/core/gzip/`)

## Responsibility

Declarative package recipes organized by subsystem layer (`core/`, `system/`, `security/`, `networking/`, `desktop/`, `development/`, `applications/`).

## Currently Implemented (`M2 Minimal Pipeline`)

- [`packages/core/gzip/recipe.toml`](core/gzip/recipe.toml) — Declarative recipe metadata (`schema_version = 1`, upstream source IDs from `sources.lock`, build/runtime dependencies, phases `prepare`/`build`/`check`/`install`, normalized ownership `0:0`, `SOURCE_DATE_EPOCH`, expected outputs and ELF binaries).
- [`packages/core/gzip/build.sh`](core/gzip/build.sh) — Phase-driven Bash recipe executed inside an offline, read-only-rootfs sandbox by `build/scripts/build-package.sh` / `furrbyte_build build-package`.

## Planned

- Full package set across `core/`, `system/`, `security/`, `networking/`, `desktop/`, `development/`, and `applications/`, plus `.fur` Zstandard archive packing/signing integration in M3.

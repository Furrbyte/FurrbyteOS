# Build Infrastructure (`build/`)

**Target Milestones:** M1 — Bootstrap, M2 — Build Infrastructure  
**Status:** Implemented & Tested for M1 and Minimal M2 Package Pipeline (CI artifact runners & full multi-package DAG planned)

## Responsibility

Owns the core build engine (`build/engine/furrbyte_build/`), M1 multi-pass dependency DAG (`build/manifests/m1-build-plan.toml`), minimal M2 isolated package builder (`m2_builder.py`), build workspace isolation, and validation/execution scripts.

## Implemented & Tested (`M1` + Minimal `M2`)

- `build/engine/furrbyte_build/` — Pure Python 3.11+ stdlib package implementing:
  - M1 validation & bootstrap: `host-check`, `workspace-check`, `manifest-check`, `verify-sources`, `fetch-sources`, `build-toolchain`, `verify-toolchain`, `build-temp-tools`, `verify-temp-tools`, `verify-chroot-env`, `verify-native-compiler`, `build-stage2`, `build-base-system`, `verify-base-system`, `build-kernel-boot`.
  - M2 package pipeline (`m2_builder.py`): `fetch-package-sources` (separated source fetch), `build-package` (offline `unshare --net` + read-only target rootfs sandbox, `SOURCE_DATE_EPOCH`, normalized `0:0` staging, ELF/DSO audit, content-addressed cache key, file manifest + JSON report + per-phase logs), and `compare-m2-builds` (reproducibility diff).
- `build/manifests/m1-build-plan.toml` — Complete 5-stage M1 dependency DAG covering 70 sources across 99 build steps.
- `build/scripts/validate-manifests.sh` — Entrypoint wrapper validating manifests and printing deterministic build order.
- `build/scripts/build-package.sh` — Entrypoint wrapper delegating to `python3 -m furrbyte_build build-package`.

## Limitations & Planned Extensions

- M2 currently executes and proves single-recipe builds on `packages/core/gzip/` (`31/31` bit-for-bit reproducible clean builds + cache hit); full package-level DAG dependency scheduling, `.fur` archive emission, and automated CI artifact builds remain planned for late M2 / M3.

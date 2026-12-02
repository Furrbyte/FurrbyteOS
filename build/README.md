# Build Infrastructure (`build/`)

**Target Milestones:** M1 — Bootstrap, M2 — Build Infrastructure  
**Status:** Implemented & Tested for M1; M2 build cache / CI artifact runners planned

## Responsibility

Owns the core build engine (`build/engine/furrbyte_build/`), M1 multi-pass dependency DAG (`build/manifests/m1-build-plan.toml`), build workspace isolation, and validation scripts.

## Implemented (`M1`)

- `build/engine/furrbyte_build/` — Pure Python 3.11+ stdlib package implementing `host-check`, `workspace-check`, `manifest-check`, `verify-sources`, `fetch-sources`, `build-toolchain`, `verify-toolchain`, `build-temp-tools`, `verify-temp-tools`, `verify-chroot-env`, `verify-native-compiler`, `build-stage2`, `build-base-system`, `verify-base-system`, and `build-image`.
- `build/manifests/m1-build-plan.toml` — Complete 5-stage M1 dependency DAG covering 70 sources across 99 build steps (`bootstrap-toolchain`, `cross-temp-tools`, `chroot-temp-tools`, `base-system`, `kernel-boot`).
- `build/scripts/validate-manifests.sh` — Entrypoint wrapper validating manifests and printing deterministic build order.

## Not Implemented (Planned for M2)

- Automated build cache management (`build/cache/`).
- Generalized M2 package sandbox & CI artifact builders (`build/sandbox/`, `build/ci/`).

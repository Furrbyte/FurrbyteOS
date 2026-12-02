# Build Infrastructure (`build/`)

**Target Milestones:** M1 — Bootstrap, M2 — Build Infrastructure  
**Status:** Partially implemented

## Responsibility

Owns the core build engine (`build/engine/furrbyte_build/`), M1 multi-pass dependency DAG (`build/manifests/m1-build-plan.toml`), build workspace isolation, and validation scripts.

## Implemented (M1.0)

- `build/engine/furrbyte_build/` — Pure Python 3.11+ stdlib package implementing `host-check`, `workspace-check`, `manifest-check`, and `verify-sources`.
- `build/manifests/m1-build-plan.toml` — Complete 5-stage M1 dependency DAG covering 70 sources across 88 build steps.
- `build/scripts/validate-manifests.sh` — Entrypoint wrapper validating manifests and printing deterministic build order.

## Not Implemented (Planned for M1.2–M2)

- Automated recipe execution runner and isolated chroot/namespace sandbox (`build/sandbox/`).
- Source/build cache management (`build/cache/`).
- Automated build CI runners (`build/ci/`).

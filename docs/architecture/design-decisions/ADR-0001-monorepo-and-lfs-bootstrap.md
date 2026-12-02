# ADR-0001: Monorepo Layout and LFS-Aligned Source Bootstrap

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1 — Bootstrap

## Context

Furrbyte Linux spans tightly coupled subsystems during early development: bootstrap toolchain specs, build engine, source manifests, M1 system configuration, `furpkg` design, security models, and verification suites. Splitting these into separate repositories before M1/M2 stabilizes would introduce multi-repo version skew and CI friction.

At the same time, Furrbyte must be an independent source-based distribution rather than a script wrapper around an existing distro's root filesystem or package manager.

## Decision

1. **Monorepo (`Furrbyte/FurrbyteOS`):** Maintain all distribution subsystems in a single monorepo organized into top-level directories (`bootstrap/`, `build/`, `packages/`, `package-manager/`, `system/`, `security/`, `privacy/`, `desktop/`, `installer/`, `iso/`, `tests/`, `infrastructure/`, `docs/`, `branding/`).
2. **LFS 13.0-systemd Methodology:** Bootstrap the initial `x86_64` system from upstream source archives using a multi-pass cross-compilation and clean-chroot strategy aligned with Linux From Scratch 13.0 (systemd edition).
3. **No Upstream Source Blobs in Git:** Source tarballs, build caches, build artifacts, and disk images live strictly outside Git.

## Consequences

- Cross-cutting manifest, tooling, and documentation changes are atomic in a single PR and verified by one CI pipeline.
- Strict `.gitignore` and workspace isolation enforcement are mandatory so large build outputs never pollute Git.
- Subsystems may later split into dedicated repositories if release cadence requires it (after M3/M4).

## Security & Reproducibility Impact

- Every M1 binary is traceable to an explicit manifest entry and reproducible step in the dependency DAG rather than an opaque host tarball.

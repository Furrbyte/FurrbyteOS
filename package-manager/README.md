# Package Manager (`package-manager/`)

**Target Milestone:** M3 — `furpkg` (Design specs drafted in M1.0)  
**Status:** Planned — Not implemented

## Responsibility

Native Furrbyte package ecosystem:
- `furpkg/` — Package manager CLI
- `furbuild/` — Recipe-to-`.fur` builder
- `furrepo/` — Signed repository management
- `furverify/` — Ed25519 signature and SHA-256 verification
- `libfur/` — Shared package & transaction library
- `tests/` — Package manager unit and integration tests

See design specifications under `docs/packaging/`. No runtime package manager code is implemented yet.

# Package Manager (`package-manager/`)

**Target Milestones:** M3 (`libfur`, `furpkg`), M4 (`furrepo`)  
**Status:** M3.0–M3.2 & M4 Implemented & Tested (`libfur`, `furpkg`, `furrepo`)

## Workspace Layout

- `Cargo.toml` / `Cargo.lock` — Rust workspace (compiled offline with Furrbyte target `rustc 1.93.1` using external `$WS/cache/cargo-vendor/package-manager`).
- [`libfur/`](libfur/Cargo.toml) — Authoritative Rust library implementing:
  - Experimental `.fur` v1 deterministic Zstandard tar format (`ADR-0008`), `.FURINFO.toml`, canonical `.FURFILES.sha256`, and Ed25519 `.FURSIGN.ed25519` signing/verification.
  - Path normalization, reserved-path blocking (`var/lib/furpkg`), symlink-escape rejection, resource limits, and privileged-mode guards.
  - Non-SemVer version/release comparison (`FurVersion`, `DependencySpec`), deterministic dependency/conflict/reverse-dep planner.
  - Bundled SQLite 3 state store (`state.db`), exclusive `flock`, two-phase write-ahead filesystem transaction journal (`PREPARED` -> `APPLYING` -> `COMMITTED`), config file `.furnew` preservation, declarative triggers, and crash `recover`.
- [`furpkg/`](furpkg/Cargo.toml) — Thin CLI (`pack`, `inspect`, `verify`, `init`, `install`, `upgrade`, `remove`, `list`, `info`, `verify-installed`, `recover`, `keygen`, `repo-add`, `repo-sync`, `repo-search`, `repo-install`).
- [`furrepo/`](furrepo/Cargo.toml) — TUF v1.0.31 signed repository publisher/verifier (`init`, `add`, `verify`, `rotate-root`, see [`ADR-0009`](../docs/architecture/design-decisions/ADR-0009-tuf-signed-repository-and-furrepo.md)).

See [`ADR-0008`](../docs/architecture/design-decisions/ADR-0008-furpkg-format-state-store-and-fs-transactions.md) and [`docs/packaging/package-format.md`](../docs/packaging/package-format.md).

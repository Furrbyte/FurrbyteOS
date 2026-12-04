# ADR-0009: Signed Development Repository Protocol (TUF v1.0.31) and `furrepo` Architecture

- **Status:** Accepted (Milestone M4 Implementation)
- **Date:** 2026-12-02
- **Milestone:** M4 — Signed Repository (`furrepo` & `furpkg` repo client)

---

## Context

Milestone M4 requires a cryptographically signed local development repository (`furrepo`) and matching client verification inside `libfur` / `furpkg`, covering:
- TUF roles: `root`, `targets`, `snapshot`, and `timestamp` with Ed25519 signatures, SHA-256 digests, file lengths, monotonic versions, and expiration timestamps.
- Atomic repository publication so clients never observe torn or mixed metadata states.
- Verified root key rotation (`N.root.json` -> `N+1.root.json`) and persistent client trust state.
- Deterministic negative tests (bad signature, tampered payload, expired metadata, version rollback, mixed snapshot/targets, incomplete publish, root key rotation) using a controllable test clock rather than modifying host system time.

### Evaluation of Rust TUF Crates on Furrbyte Target `rustc 1.93.1`

- `tough 0.24.0` (`awslabs/tough`): requires `aws-lc-rs` + `tokio` + `rustls`, introducing C/C++ + `bindgen`/`clang` build prerequisites not present in the minimal Stage 3 Furrbyte rootfs.
- `tuf 0.3.0-beta9` (`theupdateframework/rust-tuf`): pre-release beta pinned to legacy `ring 0.16` and `http 0.2`.

---

## Decision

1. **Protocol Standard:** Implement **The Update Framework (TUF) Specification v1.0.31** metadata and client verification workflow (§5.3–§5.7) inside `libfur::repo`, shared identically by `furrepo` (publisher/verifier) and `furpkg` (client).
2. **Cryptographic & Serialization Primitives (Audited Standard Crates Only — Zero Custom Crypto):**
   - Canonical JSON signing payload: **`olpc-cjson 0.1`** (standard TUF canonical JSON formatter, identical to `tough`).
   - Signatures: **`ed25519-dalek 2`** (Ed25519).
   - Digests: **`sha2 0.10`** (SHA-256).
   - Timestamps & controllable test clock: **`chrono 0.4`**.
3. **Repository Layout (TUF v1.0.31):**
   ```text
   <repo-dir>/
   ├── metadata/
   │   ├── 1.root.json
   │   ├── <N>.root.json
   │   ├── root.json             # Copy of latest root for initial bootstrap distribution
   │   ├── timestamp.json
   │   ├── snapshot.json
   │   └── targets.json
   └── targets/
       ├── index.json            # Searchable Furrbyte package catalog (covered as a TUF target!)
       └── <name>-<ver>-<rel>-<arch>.fur
   ```
   - `index.json` is itself listed in `targets.json` with exact `length` and `sha256`, binding package search/dependency resolution directly to the signed TUF root of trust.
   - Local development private keys live strictly outside Git (e.g., `$WS/keys/tuf-dev/` with mode `0600`). Only initial `1.root.json` (public keys only) is distributed to clients.
4. **Atomic publication.** Publishers hold one filesystem lock while building a sibling repository tree. Unchanged files are hard-linked. Updated files are written separately and synced. A Linux directory exchange publishes the complete generation, including the index, targets and metadata. Rebuilding an existing package ID with different bytes requires a new release number. The repository and its staging directory must reside on the same filesystem with hard-link and directory-exchange support.
5. **Client State & Controllable Test Clock:**
   - Trusted client metadata state is persisted per-repository under `<root>/var/lib/furpkg/repos/<repo_name>/` (`repo.toml`, `root.json`, `timestamp.json`, `snapshot.json`, `targets.json`, `index.json`) and updated atomically only after full verification of all four roles.
   - Both `furpkg` and `furrepo verify` accept an explicit test clock override (`--now-utc <RFC3339>`) so expiration tests never mutate system clocks.
6. **Transport (M4 Scope):** Support `file://` and HTTP/1.1 (`http://127.0.0.1:...` / QEMU private network `http://10.0.2.2:...`) without trusting transport security (all integrity/authenticity comes from TUF Ed25519 + SHA-256). HTTPS transport integrates in M6 once CA certificates and TLS networking are deployed.

---

## Consequences

- Keeps `furpkg` and `furrepo` lightweight, self-contained, and buildable offline in Stage 3 Furrbyte with zero `clang`/`ring`/`tokio` dependencies.
- Guarantees full TUF v1.0.31 protection against arbitrary package tampering, mix-and-match, freeze/expiration, rollback, and key compromise via verified root rotation.

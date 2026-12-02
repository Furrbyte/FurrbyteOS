# Furrbyte Signed Repository Format Specification

> [!NOTE]
> **Status:** TUF v1.0.31 signed development repository implemented and tested in [`package-manager/furrepo`](../../package-manager/furrepo/Cargo.toml) and `libfur::repo` (see [`ADR-0009`](../architecture/design-decisions/ADR-0009-tuf-signed-repository-and-furrepo.md)).

---

## 1. Security Model: Repository as Trust Anchor

Downloading a package whose SHA-256 matches an unsigned metadata file is **not secure**. In Furrbyte, the repository root metadata signed with an offline-protected Ed25519 key hierarchy is the primary trust root:

1. **Key Separation:** Separate signing keys for `dev`, `testing`, and `production` repositories. Private keys are never stored in Git or on build workers.
2. **Replay & Rollback Protection:** Root and snapshot metadata carry strictly monotonic `epoch` numbers and `expires_at` UTC timestamps. `furverify` rejects expired or older-epoch metadata relative to locally persisted state.
3. **Zero Trust in Transport:** Mirrors are untrusted storage; even over HTTPS, every index and `.fur` archive is verified cryptographically.

---

## 2. Repository Layout

```text
<repo-root>/
├── furbyte-repo.toml          # Repository descriptor (name, arch, channels)
├── metadata/
│   ├── root.json              # Trusted key IDs, key rotation policy, threshold, expires_at
│   ├── root.json.sig          # Ed25519 signature(s) by root keys
│   ├── snapshot.json          # Monotonic epoch, expires_at, SHA-256 of index.toml.zst
│   ├── snapshot.json.sig      # Ed25519 signature by repository snapshot key
│   └── index.toml.zst         # Full package index (names, versions, deps, SHA-256 of .fur)
└── pool/
    └── x86_64/
        └── <name>-<version>-<release>-x86_64.fur
```

---

## 3. Verification Flow in `furverify`

1. Verify `root.json` signature against locally pinned trust anchor (handle valid key rotation chain if newer `root.json` version exists).
2. Verify `snapshot.json.sig` against the snapshot public key authorized in `root.json`.
3. Enforce `snapshot.epoch >= local_state.last_epoch` and `now <= snapshot.expires_at`.
4. Verify SHA-256 of `index.toml.zst` against `snapshot.json`.
5. Look up requested `.fur` entry in `index.toml.zst`, verify exact package SHA-256 (and `.FURSIGN.ed25519` if present) before handing off to `furpkg` installation staging.

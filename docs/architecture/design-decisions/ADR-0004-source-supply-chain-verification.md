# ADR-0004: Source Supply-Chain Verification Policy

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1 — Bootstrap

## Context

LFS publishes an `md5sums` list alongside `wget-list` for convenience, and many ad-hoc bootstrap scripts either skip cryptographic checks, rely solely on MD5, or pipe remote scripts into a shell. MD5 is cryptographically broken against collision attacks, and LFS does not publish an official `sha256sums` file for LFS 13.0-systemd (verified HTTP 404).

For an independent security-oriented distribution, source ingestion is the primary trust root.

## Decision

1. **Reject MD5 as a Security Primitive:** `sources.lock` NEVER trusts MD5 digests. Every source entry uses `sha256` alongside `verification_status` (`"pinned"` vs `"pending-pin"`).
2. **No Fabricated Hashes:** Until a developer ingests and verifies upstream sources against trusted GPG signatures or official upstream checksum announcements, entries remain explicitly marked `verification_status = "pending-pin"` and `sha256 = ""`.
3. **Fail-Closed Verification Engine:** `furrbyte_build verify-sources` MUST fail with non-zero exit status if any source is unpinned, missing, corrupted, escapes `sources_dir` via path traversal/symlinks, or fails signature verification.
4. **HTTPS Only:** Manifests reject non-HTTPS (`http://`, `ftp://`) source and signature URLs.
5. **Isolated GPG Verification:** GPG verification uses an ephemeral `GNUPGHOME` (`tempfile.TemporaryDirectory()`), imports only audited public keys from `bootstrap/manifests/keyrings/`, supports both detached signatures (`gpg-detached`) and kernel.org uncompressed `.tar.sign` signatures (`gpg-tar-sign`), and requires both `GOODSIG` and `VALIDSIG` status tokens.
6. **Separation of Keys:** Development, test repository, and production release signing keys will be strictly separated; private keys are never committed to Git.

## Consequences

- `verify-sources` intentionally exits `2` (`FAIL`) right now because all 70 entries in `sources.lock` are `pending-pin`.
- Adding a dedicated M1.1/M1.2 audited key-import and SHA-256 pinning workflow is required before automated source compilation begins.

## Security & Reproducibility Impact

- Prevents TOCTOU/mirror-compromise attacks and silent verification bypasses.
- Guarantees that no build can claim verified upstream provenance until real SHA-256 hashes (and upstream signatures where published) are recorded in `sources.lock`.

# ADR-0006: Unsigned Source Verification and Provenance Policy

- **Status:** Accepted
- **Date:** 2026-12-02
- **Milestone:** M1.1 — Source Supply Chain

## Context

Among the 70 upstream sources declared in `bootstrap/manifests/sources.lock`, 55 upstream projects distribute OpenPGP signatures (49 detached `.sig`/`.asc` including `zlib`, `procps-ng`, `psmisc`, and 6 kernel.org uncompressed `.tar.sign`), whereas 15 sources (6 PyPI sdists, 6 GitHub/PyPI/build releases including `systemd 259.1`, `Python 3.14.3` via PEP 761 Sigstore, `pkgconf 2.5.1`, `ninja`, `libffi`, `lz4`, `iana-etc`, 1 CPAN release `perl 5.42.0`, and 1 LFS patch `glibc-fhs-1.patch`) do not publish detached OpenPGP signatures alongside their tarball URLs.

Furrbyte's supply-chain policy (`ADR-0004`) rejects LFS `md5sums` as a standalone trust root and mandates fail-closed verification.

## Decision

1. **Per-Entry Provenance Tracking in `sources.lock`:** Every pinned source entry must record:
   - `provenance_method`: one of `gpg-detached`, `gpg-tar-sign`, `pypi-api-sha256`, `cpan-sha256`, `upstream-cross-verified`, `manual-diff-audit`
   - `provenance_reference`: exact HTTPS URL(s) or audit identifier documenting how authenticity was established
   - `gpg_fingerprint`: exact 40-character uppercase hex OpenPGP key fingerprint (mandatory whenever `signature_type != "none"`)
   - `provenance_verified_at`: ISO date (`YYYY-MM-DD`) of verification
2. **GPG-Signed Sources (`gpg-detached`, `gpg-tar-sign`):** Audited upstream public keys (`*.asc`) live in `bootstrap/manifests/keyrings/`, verified against official maintainer fingerprints, and `verify-sources` strictly checks BOTH `GOODSIG`/`VALIDSIG` and the pinned `gpg_fingerprint`.
3. **Historical Releases Whose Signing Key Expired After Signing (`allow_expired_key`):**
   - For pinned historical upstream releases where the OpenPGP key was valid at signature creation (`sig_ts < key_exp_ts`) and reached planned expiration afterward (`file-5.46`, `make-4.4.1`, `openssl-3.6.1`), `sources.lock` may set explicit per-entry `allow_expired_key = true` paired with independent cross-verification notes.
   - `parse_gpg_status()` defaults to `allow_expired_key = false`, always rejects `REVKEYSIG`, `EXPSIG`, `BADSIG`, `NO_PUBKEY`, and `ERRSIG`, and even with `allow_expired_key = true` requires `VALIDSIG`, exact `gpg_fingerprint` match, and `max(KEYEXPIRED) > sig_ts`.
4. **Approved Alternative Verification for Unsigned Sources (`signature_type = "none"`):**
   - **PyPI (`pypi-api-sha256`):** Verify computed SHA-256 against the official PyPI JSON API (`https://pypi.org/pypi/<pkg>/<ver>/json`) `digests.sha256`.
   - **CPAN (`cpan-sha256`):** Verify computed SHA-256 against CPAN's published `.sha256.txt` (`https://www.cpan.org/src/5.0/perl-<ver>.tar.xz.sha256.txt`) and cross-check independent distro manifests.
   - **Patches (`manual-diff-audit`):** Inspect the complete text diff line-by-line before computing and pinning SHA-256.
   - **GitHub / Sigstore / Tarball Archives (`upstream-cross-verified`):** Verify SHA-256 against official upstream release/tag/Sigstore metadata AND independent Linux distribution source manifests over HTTPS (Arch Linux `PKGBUILD`, Gentoo `Manifest`, Fedora `sources`, Debian).
5. **Fail-Closed Guarantee Preserved:** `verify-sources` refuses any pinned entry lacking valid provenance metadata or failing SHA-256/GPG/fingerprint validation.

## Consequences

- Closes Unresolved Question Q7 with a transparent, auditable protocol for all 70 M1 sources without weakening `verify-sources`.
- Any future unsigned upstream release lacking independent verification cannot be pinned until manually audited.

## Security & Reproducibility Impact

- Prevents silent key substitution on GPG-signed sources by pinning each entry's exact `gpg_fingerprint`.
- Establishes multi-source HTTPS provenance for unsigned upstreams instead of blindly trusting a single mirror download.

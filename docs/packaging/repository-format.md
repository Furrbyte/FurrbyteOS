# Furrbyte Signed Repository Format Specification

> [!NOTE]
> **Status:** Implemented and tested in [`package-manager/furrepo`](../../package-manager/furrepo/Cargo.toml) and [`libfur::repo`](../../package-manager/libfur/src/repo.rs) following **TUF v1.0.31** (see [`ADR-0009`](../architecture/design-decisions/ADR-0009-tuf-signed-repository-and-furrepo.md)).

---

## 1. Security Model: TUF v1.0.31 + Defense-in-Depth Package Signatures

Downloading a package whose SHA-256 matches an unsigned index is **not secure**. Furrbyte enforces two independent cryptographic layers:

1. **Repository Layer (TUF v1.0.31):** Four distinct Ed25519 roles (`root`, `targets`, `snapshot`, `timestamp`) signed over OLPC / TUF Canonical JSON (`olpc-cjson`). Key IDs are strictly bound to `SHA-256(canonical_json(key))`, and threshold verification deduplicates signers by canonical public key bytes.
2. **Package Layer (`.fur` v1 Ed25519):** Every `.fur` archive carries `.FURINFO.toml`, `.FURFILES.sha256`, and `.FURSIGN.ed25519`. `furpkg` verifies the package signature against the pinned public key (`<root>/etc/furpkg/dev-pkg.pub` or `--pubkey`) and cross-checks `name`, `version`, `release`, `architecture`, and archive SHA-256 against the TUF-verified index entry.
3. **Replay, Freeze, Rollback & Endless-Data Protection:**
   - Strictly monotonic version numbers per role (`checked_add(1)` on publish, rollback rejection on client).
   - Fixed UTC expiration windows enforced against the client's system clock.
   - Per-request download size caps (`1 MiB` for `root.json`/`timestamp.json`, exact signed `length` for `snapshot.json`, `targets.json`, `index.json`, and every `.fur` target) plus connect/read/speed timeouts on HTTP and HTTPS.
4. **Zero Trust in Transport:** Mirrors are untrusted storage; every metadata document, index, and `.fur` archive is cryptographically verified before persistence or staging.

---

## 2. Repository Layout

```text
<repo-root>/
├── .furrepo.lock                       # Mode 0600 exclusive flock(2) file (mutating publisher ops)
├── metadata/
│   ├── 1.root.json                     # Versioned root metadata chain (1.root.json, 2.root.json, ...)
│   ├── <N>.root.json                   # Latest versioned root metadata (signed by old & new root keys on rotation)
│   ├── root.json                       # Current root metadata (keys, role keyids, thresholds, expires)
│   ├── targets.json                    # Signed target lengths & SHA-256 hashes (index.json + all *.fur)
│   ├── snapshot.json                   # Signed version, length & SHA-256 of targets.json
│   └── timestamp.json                  # Short-lived signed version, length & SHA-256 of snapshot.json
└── targets/
    ├── index.json                      # Structured package catalog (names, versions, deps, sha256, length)
    └── <name>-<version>-<release>-<arch>.fur
```

- `consistent_snapshot` is currently `false`; atomic directory snapshot exchange (`renameat2(RENAME_EXCHANGE)`) guarantees readers always observe a complete, consistent generation.
- Every role created by `furrepo init` starts with threshold `1` (multi-signer thresholds are supported in `verify_tuf_threshold` for future production promotion).

---

## 3. Metadata Expiration Windows

| Role | Default Expiry Window | Purpose |
| :--- | :--- | :--- |
| `timestamp.json` | **24 hours** | Freeze protection; refreshed on every publish or scheduled `furrepo refresh` |
| `snapshot.json` | **7 days** | Mix-and-match protection across metadata versions |
| `targets.json` | **30 days** | Authorizes `targets/index.json` and every `.fur` target digest/length |
| `root.json` | **365 days** | Trust anchor authorizing all role keys and thresholds |

> [!IMPORTANT]
> Because `timestamp.json` expires after **24 hours**, repository hosts must run `furrepo refresh` on a recurring schedule (e.g. every 6–12 hours via cron or a systemd timer) even when no new packages are added.

---

## 4. Key Handling

Private role keys are stored **outside the published `<repo-root>` directory** in `--key-dir` (never committed to Git):

```text
<key-dir>/
├── root.key                            # Active root signing key (created with O_CREAT|O_EXCL, mode 0600)
├── root.v<N>.key                       # Archived root keys preserved across rotations (never overwritten)
├── targets.key                         # Online targets signing key (mode 0600)
├── snapshot.key                        # Online snapshot signing key (mode 0600)
└── timestamp.key                       # Online timestamp signing key (mode 0600)
```

- All private keys are created atomically with mode `0600` (`create_new(true)` or `0600` temp file + atomic `rename` on rotation) so keys are never briefly world-readable.
- In development setups, `furrepo init` writes all four keys into `--key-dir`. For production repositories, `root.key` should be moved to offline storage after initialization and only brought online for `furrepo rotate-root` or `furrepo refresh --resign-root`.

---

## 5. Publisher CLI (`furrepo`)

All mutating operations acquire `<repo-root>/.furrepo.lock` (`0600`, `flock(LOCK_EX | LOCK_NB)`) and publish changes atomically via snapshot exchange:

| Command | Behavior |
| :--- | :--- |
| `furrepo init --repo-dir <dir> --key-dir <keys> [--force]` | Generates fresh Ed25519 role keys and v1 metadata + empty `targets/index.json`. Refuses to overwrite existing metadata or keys unless `--force` is passed (which backs up existing metadata and keys into timestamped backup directories first). |
| `furrepo add --repo-dir <dir> --key-dir <keys> --package <file.fur>... [--pkg-pubkey <pub>]` | Cryptographically verifies the existing repository metadata chain, role key bindings, and all on-disk `.fur` target digests before trusting existing state; ingests each incoming `.fur` in a single read (zero TOCTOU), verifies it, and publishes bumped `targets.json`, `snapshot.json`, and `timestamp.json`. |
| `furrepo refresh --repo-dir <dir> --key-dir <keys> [--snapshot] [--targets] [--resign-root]` | Verifies current repository state and re-signs expiring metadata with `checked_add(1)` version bumps. Always refreshes `timestamp.json`; optionally refreshes `snapshot.json`, `targets.json` (implies `--snapshot`), and/or extends `root.json` expiry by 365 days without rotating keys (`--resign-root`). |
| `furrepo rotate-root --repo-dir <dir> --key-dir <keys>` | Verifies that the loaded root key matches the published `root.json`, builds and verifies `<N+1>.root.json` (signed by both old and new root keys per TUF §5.3.4) in memory before touching key files, publishes `<N+1>.root.json` + `root.json` atomically, archives `root.v<N>.key` without overwriting, and replaces `root.key` atomically (`0600`). |
| `furrepo verify --repo-dir <dir> --trusted-root <root.json>` | Runs the full TUF client verification chain against `<repo-root>` and validates every target `.fur` file's length and SHA-256 digest on disk. |

---

## 6. Client Verification Flow (`libfur::repo` / `furpkg`)

1. **Root Update (TUF §5.3):** Starting from the locally pinned `<root>/var/lib/furpkg/repos/<name>/root.json`, iteratively fetches `metadata/<N+1>.root.json` (capped at `1 MiB`, `checked_add(1)`). Each new root must satisfy **both** the previous root threshold and the new root threshold. If `timestamp` or `snapshot` keys or thresholds change during rotation, locally cached `timestamp`/`snapshot` version floors are discarded (TUF §5.3.11). Final root must not be expired.
2. **Timestamp Verification (TUF §5.4):** Fetches `metadata/timestamp.json` (capped at `1 MiB`), verifies Ed25519 threshold against `root.json`, enforces monotonic version (`>= prev_ts_ver`), and checks expiration.
3. **Snapshot Verification (TUF §5.5):** Fetches `metadata/snapshot.json` capped at the signed `length` in `timestamp.json`, verifies exact length and SHA-256, verifies Ed25519 threshold and version equality, enforces monotonic version (`>= prev_snap_ver`), and checks expiration.
4. **Targets Verification (TUF §5.6):** Fetches `metadata/targets.json` capped at the signed `length` in `snapshot.json`, verifies exact length and SHA-256, verifies Ed25519 threshold and version equality, enforces monotonic version (`>= prev_targets_ver`), and checks expiration.
5. **Index & Target Verification (TUF §5.7):** Fetches `targets/index.json` capped at its signed `length` in `targets.json` and verifies its SHA-256. Each requested `.fur` package is fetched capped at its signed `length`, verified against `targets.json`'s SHA-256, verified structurally and cryptographically via `libfur::archive::verify_package` (including `.FURSIGN.ed25519`), and cross-checked for exact `name`, `version`, `release`, and `architecture` parity before transaction staging.

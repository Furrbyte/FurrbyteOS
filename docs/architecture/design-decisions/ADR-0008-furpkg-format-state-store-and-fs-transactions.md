# ADR-0008: `.fur` v1 Experimental Package Format, SQLite State Store, and Filesystem Transaction Protocol

- **Status:** Accepted (Experimental M3.0–M3.2 Implementation Contract)
- **Date:** 2026-12-02
- **Milestone:** M3 — `furpkg` & `libfur`

---

## Context

`ADR-0007` accepted Rust (`1.93.1`) for `libfur`, `furpkg`, and `furrepo`, while keeping two M3 implementation details open:
1. The exact on-disk state database choice and schema for installed packages (`SQLite` vs alternative).
2. The filesystem transaction and crash-recovery protocol coordinating target filesystem mutations with database commits, since SQLite's atomic commit applies only to the database file itself.

`docs/packaging/package-format.md` drafted the high-level `.fur` Zstandard tar structure. To start M3.0 cleanly without duplicating format/path/version logic in Python and Rust, `libfur` will serve as the single authoritative implementation invoked by both `furpkg` and `furrbyte_build`.

---

## Decision

### 1. Experimental `.fur` v1 Archive Layout

Archive filename: `<name>-<version>-<release>-<arch>.fur`  
Container: Deterministic POSIX `tar` compressed with Zstandard (`zstd`), with entries written in strict canonical order, normalized `uid=0`, `gid=0`, and `mtime=build_epoch`:

1. `.FURINFO.toml` — Canonical TOML metadata (`schema_version = 1`):
   - `name`, `version`, `release`, `architecture`, `description`, `license`, `upstream_url`, `build_source_id`, `build_epoch`
   - `dependencies` (list of version-constrained package specs, e.g. `"glibc >= 2.43"`)
   - `conflicts`, `provides`, `replaces`
   - `config_files` (relative paths whose user modifications are preserved on remove/upgrade)
   - `triggers` (closed declarative trigger IDs, e.g. `ldconfig`, `systemd-tmpfiles`, `depmod`)
2. `.FURFILES.sha256` — Canonical UTF-8 JSON Lines inventory (one sorted line per relative path, LF `\n`, deterministic key order):
   - Fields: `path`, `entry_type` (`file` | `dir` | `symlink`), `mode` (octal string e.g. `"0755"`), `uid`, `gid`, `size`, `sha256` (for regular files), `target` (for symlinks).
3. `.FURSIGN.ed25519` — Optional detached Ed25519 signature (JSON/hex envelope containing `key_id` and hex signature over `SHA-256(.FURINFO.toml) || SHA-256(.FURFILES.sha256)`). Unsigned `.fur` packages are rejected by default unless explicit development mode (`--allow-unsigned`) is requested.
4. `data/<relpath>` — Payload entries strictly matching `.FURFILES.sha256` 1:1 in type, mode, symlink target, size, and SHA-256 digest.

### 2. Fail-Closed Pre-Flight Validation Rules

Before writing a single byte to target paths under `<root>`, `libfur` enforces:
- Hard resource bounds (configurable defaults: max metadata size `4 MiB`, max entry count `100,000`, max single-file size `2 GiB`, max total uncompressed payload `4 GiB`) to defend against compressed archive bombs.
- Strict relative path normalization: reject leading `/`, `.` / `..` segments, NUL bytes, empty components, duplicate entries, and reserved manager paths (`var/lib/furpkg` and any descendant).
- Entry parity: every entry in `.FURFILES.sha256` must exist in `data/` with matching type/mode/size/target/SHA-256, and no unlisted entry may appear in `data/`.
- Restricted file types and privileges: reject block/char devices, FIFOs, sockets, hardlinks outside payload, and setuid/setgid bits (`mode & 0o6000 != 0`) unless explicitly permitted by policy (disabled by default in M3.0).
- Symlink safety: reject any symlink whose resolved target escapes `<root>` and perform component-by-component `lstat` traversal during staging/apply so existing symlinks under `<root>` can never redirect writes outside `<root>`.
- Root safety: `furpkg` requires an explicit initialized `<root>` directory containing `<root>/var/lib/furpkg/root.toml` (`furpkg init --root <dir>`). Direct mutations against `/` require explicit opt-in (`--allow-live-root`) intended strictly for disposable target VMs.

### 3. Local State Database: Bundled SQLite 3 (`rusqlite`)

- Installed package metadata, per-file ownership, dependency constraints, config checksums, and operation history are stored in `<root>/var/lib/furpkg/state.db` using SQLite 3 (`rusqlite` with `bundled` amalgamation compiled offline with Furrbyte GCC, avoiding extra host C library coupling during early M3).
- Concurrency protection uses an exclusive POSIX `flock` on `<root>/var/lib/furpkg/lock`.

### 4. Write-Ahead Filesystem Transaction & Crash-Recovery Protocol

Because SQLite transactions cover `state.db` only, every mutating operation (`install`, `remove`, `upgrade`) executes a two-phase filesystem journal under `<root>/var/lib/furpkg/tx/`:

1. **Lock & Clean-Check:** Acquire exclusive `flock`. If `tx/active.json` exists, abort immediately and instruct the operator to run `furpkg recover --root <root>`.
2. **Stage & Verify:** Extract and hash-verify incoming files into `<root>/var/lib/furpkg/tx/staging/<tx_id>/` (same mount as `<root>` for atomic `rename(2)`).
3. **Journal `PREPARED`:** Atomically write + `fsync` `tx/active.json` (`state = "PREPARED"`) containing the complete plan (package metadata, files to backup, files to place, files to remove, newly created dirs).
4. **Journal `APPLYING` & Mutate FS:** Update + `fsync` `tx/active.json` (`state = "APPLYING"`). Move existing overwritten/removed files into `tx/backup/<tx_id>/`; atomically `rename` staged files into `<root>/<relpath>`.
5. **SQLite Commit:** Execute a single `BEGIN IMMEDIATE ... COMMIT` transaction on `state.db` recording the new package state, file ownership, dependencies, and history entry.
6. **Journal `COMMITTED` & Cleanup:** Update + `fsync` `tx/active.json` (`state = "COMMITTED"`), remove any leftover obsolete files, delete `tx/staging/<tx_id>`, `tx/backup/<tx_id>`, and `tx/active.json`, then release `flock`.
7. **Deterministic `recover`:**
   - `PREPARED`: No target files were touched -> delete staging directory and `active.json`.
   - `APPLYING`: SQLite did NOT commit -> roll back by removing newly placed files, restoring all backed-up files from `tx/backup/<tx_id>/`, pruning newly created empty directories, and clearing `tx/`.
   - `COMMITTED`: SQLite DID commit -> roll forward by completing removal of any remaining obsolete files listed in the journal and clearing `tx/`.

---

## Consequences

- Single source of truth in Rust (`libfur`) for `.fur` format, path safety, version ordering, state DB, and crash recovery; `furrbyte_build` (Python) delegates packing via `furpkg pack`.
- Deterministic fault injection (`FURPKG_INJECT_FAULT`) can prove real recovery at `after_prepare`, `mid_apply`, `before_db_commit`, and `after_db_commit` without modifying production logic.
- Full-OS rollback remains distinct from single-transaction package recovery and will integrate with Btrfs snapshots in M8.

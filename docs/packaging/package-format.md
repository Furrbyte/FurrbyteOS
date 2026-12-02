# `.fur` Package Format Specification

> [!NOTE]
> **Status:** Experimental v1 implemented and verified in [`package-manager/libfur`](../../package-manager/libfur/Cargo.toml) and `furpkg` (see [`ADR-0008`](../architecture/design-decisions/ADR-0008-furpkg-format-state-store-and-fs-transactions.md)).

---

## 1. Overview

`.fur` is the native binary/source-built package archive format for Furrbyte Linux, designed for atomic installation, cryptographic provenance, and clean dependency management without delegating to external distribution package managers.

**Naming Convention:** `<name>-<version>-<release>-<arch>.fur`  
Example: `plasma-6.x.x-1-x86_64.fur`

---

## 2. Container Structure

A `.fur` package is a deterministic Zstandard-compressed tar container (`tar` + `zstd`) with an explicit ordered header layout so metadata and cryptographic verification occur **before** payload extraction:

```text
<package>.fur (tar.zst)
├── .FURINFO.toml          # Machine-readable package metadata (name, version, arch, deps, license)
├── .FURFILES.sha256       # Canonical file inventory: mode, uid/gid/user/group, size, symlink target, SHA-256
├── .FURSIGN.ed25519       # Detached Ed25519 signature over canonical metadata + .FURFILES.sha256 (optional if bound strictly via signed repo manifest; prod releases require signature)
└── data/                  # Target filesystem payload rooted at /
    └── usr/...
```

### Example `.FURINFO.toml`

```toml
schema_version = 1
name = "plasma"
version = "6.x.x"
release = 1
architecture = "x86_64"
description = "KDE Plasma desktop environment"
license = "GPL-2.0-or-later"
upstream_url = "https://kde.org/"
build_source_id = "plasma-desktop"
build_epoch = 1796160000

dependencies = [
    "qt6 >= 6.8",
    "systemd >= 259",
    "mesa",
]
conflicts = []
provides = []
```

---

## 3. Atomicity & Transaction Safety Rules

`furpkg` installs and upgrades must uphold:
1. **Pre-flight Verification:** Verify `.FURSIGN.ed25519` (or repository-pinned package SHA-256) and `.FURFILES.sha256` before extracting any payload byte into target root.
2. **File Conflict Detection:** Refuse to overwrite files owned by another installed package unless explicitly declared as `replaces` and validated.
3. **Write-Ahead Transaction Journal:** Record intent before staging files into a temporary directory on the target filesystem, atomically rename/swap, and support crash recovery on interrupted transactions.
4. **No Arbitrary Unverified Hooks:** Pre/post hooks must be declarative triggers where possible (e.g., `ldconfig`, `systemd-tmpfiles`, `depmod`, `glib-compile-schemas`) rather than unbounded root shell scripts.

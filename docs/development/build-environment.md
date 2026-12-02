# Build Environment and Workspace Isolation

**Target Component:** `furrbyte_build.workspace`, `furrbyte_build.host_check`, `furrbyte_build.toolchain`  
**Status:** Specification, tooling, WSL2 Debian 13 build host (`furrbyte-builder` on `E:`), and M1.2 cross-toolchain workspace implemented and verified

---

## 1. Workspace Isolation Model

All downloads, unpacking, compilation, staging, target rootfs assembly, and boot image output MUST take place in an isolated directory referenced by `FURRBYTE_WORKSPACE` **strictly outside the Git repository**.

### Required Workspace Directory Layout

When initialized via `furrbyte_build workspace-check --workspace <PATH> --init`, the following layout is created:

| `$FURRBYTE_WORKSPACE/sources` | Downloaded upstream tarballs, patches, detached signatures (read-only after verification) |
| `$FURRBYTE_WORKSPACE/rootfs` | Target Furrbyte root filesystem & sysroot (`LFS`, `FURRBYTE_SYSROOT`) |
| `$FURRBYTE_WORKSPACE/rootfs/tools` | Stage 0 host-run cross-toolchain (`FURRBYTE_TOOLS=$LFS/tools/bin/x86_64-furrbyte-linux-gnu-*`) |
| `$FURRBYTE_WORKSPACE/build` | Ephemeral per-step unpacked sources and out-of-tree build directories |
| `$FURRBYTE_WORKSPACE/staging` | Intermediate DESTDIR / package staging trees |
| `$FURRBYTE_WORKSPACE/artifacts` | Verification binaries/traces (`m1.2/`) and future GPT UEFI test images |
| `$FURRBYTE_WORKSPACE/logs` | Per-step phase logs (`m1.2/<step>/<phase>.log`) and verification logs |
| `$FURRBYTE_WORKSPACE/cache` | Isolated build/pytest caches (never in Git) |
| `$FURRBYTE_WORKSPACE/manifests` | `workspace-manifest.json`, sysroot lock, step stamps, and `m1.2-toolchain-manifest.json` |
| `$FURRBYTE_WORKSPACE/tmp` | Isolated temporary directory (`HOME`, `TMPDIR`) for build tools |

---

## 2. Host-Safety Invariants (Enforced by Code)

`furrbyte_build.workspace.validate_workspace()` enforces the following invariants before creating or touching any files:

1. **Never Inside Git:** Rejects the repository root itself, any subdirectory inside the repository, or any parent directory containing the repository root.
2. **Never Host System Paths:**
   - **POSIX forbidden prefixes:** `/`, `/bin`, `/boot`, `/dev`, `/etc`, `/lib`, `/lib64`, `/proc`, `/root`, `/run`, `/sbin`, `/sys`, `/usr`, `/var`
   - **Windows forbidden prefixes:** `C:\`, `C:\Windows`, `C:\Program Files`, `C:\Program Files (x86)`, `C:\ProgramData`
   - Also rejects the user's home directory root itself (`~`).
3. **Unprivileged Execution Only:** Refuses `uid == 0` on POSIX by default (`--allow-root` is intentionally unavailable in CLI).
4. **Path Traversal Protection:** `safe_resolve_under()` canonicalizes paths via `Path.resolve()` and rejects any filename or symlink escaping `sources/` or `workspace/`.
5. **Disk Space Check:** Checks available disk space (warns below `40 GiB` free for full M1 source/toolchain builds).

---

## 3. Sanitized Build Environment Specification

When executing Stage 0–3 build recipes (M1.2+), scripts MUST clear inherited host environment variables via `env -i` and export only deterministic build settings (recorded in `$FURRBYTE_WORKSPACE/manifests/workspace-manifest.json`):

```sh
HOME="$FURRBYTE_WORKSPACE/tmp"
TMPDIR="$FURRBYTE_WORKSPACE/tmp"
TERM="xterm-256color"
PS1='\u:\w\$ '
LC_ALL="POSIX"
LFS="$FURRBYTE_WORKSPACE/rootfs"
LFS_TGT="x86_64-furrbyte-linux-gnu"
FURRBYTE_TGT="x86_64-furrbyte-linux-gnu"
FURRBYTE_WORKSPACE="<resolved-workspace-path>"
FURRBYTE_SYSROOT="$FURRBYTE_WORKSPACE/rootfs"
FURRBYTE_TOOLS="$FURRBYTE_WORKSPACE/rootfs/tools"
FURRBYTE_STAGING="$FURRBYTE_WORKSPACE/staging"
FURRBYTE_CACHE="$FURRBYTE_WORKSPACE/cache"
CONFIG_SITE="$FURRBYTE_WORKSPACE/rootfs/usr/share/config.site"
PATH="$FURRBYTE_WORKSPACE/rootfs/tools/bin:/usr/bin:/bin"
```

Crucially, `LD_LIBRARY_PATH`, `CPATH`, `C_INCLUDE_PATH`, `CPLUS_INCLUDE_PATH`, `LIBRARY_PATH`, `PKG_CONFIG_PATH`, and locale overrides (`LANG`, `LC_CTYPE`, etc.) from the host shell MUST NOT leak into builds.

---

## 4. Build Logs and Artifact Inventory Schema

- Each build step writes stdout/stderr to `$FURRBYTE_WORKSPACE/logs/<stage>/<step-id>.log` with start/end timestamps and exit status.
- Any non-zero command terminates the pipeline immediately (`set -euo pipefail`).
- Successful builds emit `$FURRBYTE_WORKSPACE/manifests/build-inventory.json` recording:
  - Build timestamp, Git commit SHA, host kernel/toolchain versions
  - Verified source entries from `sources.lock`
  - Step execution order and exit codes
  - SHA-256 hashes of generated kernel, rootfs tarball/image, and UEFI disk image

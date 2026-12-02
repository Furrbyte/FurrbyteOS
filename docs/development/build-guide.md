# Developer Build Guide

This guide covers running both the cross-platform M1 validation tooling and the full M1.1–M1.6 LFS 13.0-systemd bootstrap pipeline on the `x86_64` Linux build host.

---

## 1. Prerequisites for Validation Tooling (Windows / Linux / CI)

The `furrbyte_build` engine uses pure Python (`>= 3.11`) standard library modules (`tomllib`, `hashlib`, `pathlib`, `subprocess`, `dataclasses`, `json`).

- **Tested on:** Python `3.14.0` + `pytest 9.1.1` on Windows 11 Pro (`x86_64`) and Python `3.13.5` + `pytest 8.3.5` inside WSL2 Debian GNU/Linux 13 (`trixie`).
- **Bash wrapper syntax checks:** GNU Bash (`bash -n`) and strict LF (`\n`) line endings.

### Running Tests and Validation Commands

From the repository root (`C:\Users\kefisto\FurrbyteOS` or `/mnt/c/Users/kefisto/FurrbyteOS`):

```bash
# 1. Run all unit & integration tests (66 tests)
python -m pytest -v

# 2. Validate sources.lock (70 pinned sources) and the 5-stage / 99-step M1 dependency DAG
PYTHONPATH=build/engine python -m furrbyte_build manifest-check --require-all-pinned --print-order

# 3. Validate host OS readiness (expected FAIL on Windows, PASS on prepared Linux builder)
PYTHONPATH=build/engine python -m furrbyte_build host-check

# 4. Validate and initialize an external workspace outside the repository
PYTHONPATH=build/engine python -m furrbyte_build workspace-check --workspace /path/to/furrbyte-ws --init
```

---

## 2. M1 Audit, Minimal M2 Package Builds & Rust Toolchain (Linux Build Host)

Run inside WSL2 Debian 13 `furrbyte-builder` against isolated working copies (`$WS/work/...`), **never** mutating `$WS/rootfs` or `$WS/artifacts/checkpoints/m1-final-baseline/`.

### M2 Minimal Package Build (`gzip 1.14`)

```bash
WS=/home/furbuild/furrbyte-workspace

# Separated source fetch & cryptographic check (runs online / populates $WS/sources)
PYTHONPATH=build/engine python3 -m furrbyte_build fetch-package-sources \
  --recipe packages/core/gzip/recipe.toml --sources-dir "$WS/sources"

# Isolated offline build (unshare --net + read-only target rootfs, SOURCE_DATE_EPOCH, 0:0 staging)
./build/scripts/build-package.sh \
  --recipe packages/core/gzip/recipe.toml --workspace "$WS" --rootfs "$WS/work/rootfs-m2-base" \
  --no-cache --build-id gzip-clean-1

# Cache-hit build & bit-for-bit reproducibility comparison
./build/scripts/build-package.sh \
  --recipe packages/core/gzip/recipe.toml --workspace "$WS" --rootfs "$WS/work/rootfs-m2-base" \
  --build-id gzip-cache-hit
PYTHONPATH=build/engine python3 -m furrbyte_build compare-m2-builds \
  "$WS/artifacts/m2/packages/gzip-1.14-1.x86_64/gzip-clean-1/file-manifest.json" \
  "$WS/artifacts/m2/packages/gzip-1.14-1.x86_64/gzip-clean-2/file-manifest.json"
```

### Target Rust `1.93.1` Offline Toolchain & Vendored Smoke Test

```bash
WS=/home/furbuild/furrbyte-workspace

# Verify pinned rust-sources.lock (curl 8.18.0, cmake 4.2.3, rustc 1.93.1-src, stage0 1.92.0)
./bootstrap/scripts/verify-sources.sh \
  --sources bootstrap/manifests/rust-sources.lock \
  --sources-dir "$WS/rust-sources" --verify-signatures

# Build offline inside $WS/work/rootfs-m2-rust (unshare --net)
JOBS=20 AUDIT_OFFLINE_NET=1 ./bootstrap/scripts/run-in-audit-chroot.sh \
  "$WS" "$WS/work/rootfs-m2-rust" /recipes/rust-toolchain/01-curl.sh
JOBS=20 AUDIT_OFFLINE_NET=1 ./bootstrap/scripts/run-in-audit-chroot.sh \
  "$WS" "$WS/work/rootfs-m2-rust" /recipes/rust-toolchain/02-cmake.sh
JOBS=20 AUDIT_OFFLINE_NET=1 ./bootstrap/scripts/run-in-audit-chroot.sh \
  "$WS" "$WS/work/rootfs-m2-rust" /recipes/rust-toolchain/03-rustc.sh
```

> Crates for `tests/rust-smoke/` are resolved once during an explicit `cargo vendor` step (locking `Cargo.lock` in Git and keeping `vendor/` externally under `$WS/cache/cargo-vendor/rust-smoke`), built completely offline via `cargo build --release --frozen --offline` (`AUDIT_OFFLINE_NET=1`), and verified inside live Furrbyte QEMU with `tests/boot/run_qemu_audit.py`.

---

## 3. Full M1 Bootstrap Build & Verification Pipeline (Linux Build Host)

Run inside WSL2 Debian 13 `furrbyte-builder` as unprivileged user `furbuild` (never host `root`):

```bash
WS=/home/furbuild/furrbyte-workspace

# M1.1: Pre-build readiness & fail-closed SHA-256 + OpenPGP source verification
./bootstrap/scripts/prepare-host.sh --workspace "$WS"
./build/scripts/validate-manifests.sh --require-all-pinned --print-order
./bootstrap/scripts/verify-sources.sh --sources-dir "$WS/sources" --verify-signatures

# M1.2 (Stage 0): Cross-toolchain bootstrap (LFS 13.0-systemd Chapter 5)
./bootstrap/scripts/build-toolchain.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-toolchain.sh --workspace "$WS"

# M1.3 (Stage 1): Cross-compiled temporary tools (LFS 13.0-systemd Chapter 6, 17 packages)
./bootstrap/scripts/build-temp-tools.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-temp-tools.sh --workspace "$WS"
# Optional explicit Stage 1 sysroot -lgcc_s compatibility check (writes separate m1.3 report):
./bootstrap/scripts/verify-toolchain.sh --workspace "$WS" --stage1-compat

# Stage 2: Rootless user/mount-namespace chroot & LFS Chapter 7 temporary tools (6 packages + /tools cleanup)
./bootstrap/scripts/verify-chroot-env.sh --workspace "$WS"
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage2
./bootstrap/scripts/build-stage2.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage2-post-cleanup

# Stage 3: Native base system (LFS Chapter 8, 68 packages) & ELF/DYN audit
./bootstrap/scripts/build-base-system.sh --workspace "$WS" --jobs 20
./bootstrap/scripts/verify-base-system.sh --workspace "$WS"
./bootstrap/scripts/verify-native-compiler.sh --workspace "$WS" --stage stage3

# M1.4 & M1.5 (Stage 4): Linux 6.18.10 kernel, systemd rootfs config & GPT/UEFI disk image
./bootstrap/scripts/build-image.sh --workspace "$WS" --jobs 20

# M1.6: Automated QEMU/OVMF+KVM boot, furuser login, reboot & poweroff verification
./bootstrap/scripts/verify-boot.sh --workspace "$WS"
```

All scripts support `--step <step-id>` for deterministic single-step reruns (verifying upstream stamps and invalidating downstream stamps where applicable).

---

## 3. Provisioning an `x86_64` Linux Build Host from Windows 11

Compiling Binutils, GCC, glibc, Linux, systemd, and booting QEMU/OVMF **cannot** execute natively on Windows 11. On this workstation (`AMD Ryzen 9 9900X`, `64 GiB RAM`), provision an `x86_64` Linux build environment before starting M1.1+:

1. Install an `x86_64` Linux distribution (Debian 13 `trixie` `furrbyte-builder` stored on NVMe `E:\FurrbyteLinux\wsl`, with `swap.vhdx` on `E:\FurrbyteLinux\`, configured in `%UserProfile%\.wslconfig` at `20` processors and `32GB` RAM).
2. **Keep `$FURRBYTE_WORKSPACE` inside Linux `ext4`** (e.g., `/home/furbuild/furrbyte-workspace`), **never** on `/mnt/c` or `/mnt/d` (NTFS mounts break POSIX permissions, subuid ownership, symlinks, and compilation performance).
3. Install host build tools inside the Linux builder:
   - Essential LFS tools: `bash`, `binutils`, `bison`, `coreutils`, `diffutils`, `findutils`, `gawk`, `gcc`, `g++`, `grep`, `gzip`, `m4`, `make`, `patch`, `perl`, `python3`, `sed`, `tar`, `texinfo`, `xz-utils`, `curl`, `gnupg`
   - Ensure `/bin/sh` points to `bash`, `/usr/bin/awk` to `gawk`, and `/usr/bin/yacc` to `bison.yacc`
   - Rootless namespace, image & QEMU tools: `podman`, `uidmap`, `fdisk`/`util-linux`, `dosfstools`, `mtools`, `e2fsprogs`, `qemu-system-x86`, `ovmf`
4. Run `./bootstrap/scripts/prepare-host.sh --workspace ~/furrbyte-workspace` and confirm `FAIL=0`.

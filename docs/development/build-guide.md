# Developer Build Guide

This guide covers running the currently implemented M1.0 validation tooling and preparing an `x86_64` Linux environment for future M1.1–M1.6 builds.

---

## 1. Prerequisites for M1.0 Validation Tooling

The M1.0 engineering validation package (`furrbyte_build`) uses pure Python (`>= 3.11`) standard library modules (`tomllib`, `hashlib`, `pathlib`, `subprocess`, `dataclasses`, `json`).

- **Tested on:** Python `3.14.0` + `pytest 9.1.1` on Windows 11 Pro (`x86_64`) and CI Ubuntu Linux (`x86_64`).
- **Bash wrapper syntax checks:** Git Bash or GNU Bash (`bash -n`).

### Running Tests and Validation Commands

From the repository root (`C:\Users\kefisto\FurrbyteOS` or Linux checkout):

```bash
# 1. Run all unit & integration tests
python -m pytest -v

# 2. Validate sources.lock and the 5-stage M1 dependency DAG
PYTHONPATH=build/engine python -m furrbyte_build manifest-check --print-order

# 3. Validate host OS readiness (expected FAIL on Windows, PASS on prepared Linux builder)
PYTHONPATH=build/engine python -m furrbyte_build host-check

# 4. Validate and initialize an external workspace
PYTHONPATH=build/engine python -m furrbyte_build workspace-check --workspace /var/tmp/furrbyte-ws --init

# 5. Fail-closed source verification (expected FAIL while sources are pending-pin)
PYTHONPATH=build/engine python -m furrbyte_build verify-sources --sources-dir /var/tmp/furrbyte-ws/sources
```

On POSIX/Linux (WSL2 `furrbyte-builder` as user `furbuild`), run pre-build checks, M1.2 cross-toolchain build, and toolchain verification:

```bash
# M1.1 pre-build readiness & source verification
./bootstrap/scripts/prepare-host.sh --workspace /home/furbuild/furrbyte-workspace
./build/scripts/validate-manifests.sh --require-all-pinned --print-order
./bootstrap/scripts/verify-sources.sh --sources-dir /home/furbuild/furrbyte-workspace/sources --verify-signatures

# M1.2 full cross-toolchain bootstrap (LFS 13.0-systemd Chapter 5)
./bootstrap/scripts/build-toolchain.sh --workspace /home/furbuild/furrbyte-workspace --jobs 12

# M1.2 single-step rerun (verifies upstream stamps, invalidates downstream stamps)
./bootstrap/scripts/build-toolchain.sh --workspace /home/furbuild/furrbyte-workspace --step libstdc++-pass1 --jobs 12

# M1.2 cross-toolchain identity, C/C++ header/CRT/lib isolation & target-loader verification
./bootstrap/scripts/verify-toolchain.sh --workspace /home/furbuild/furrbyte-workspace

# M1.3 Stage 1 temporary tools (LFS 13.0-systemd Chapter 6, 17 packages)
./bootstrap/scripts/build-temp-tools.sh --workspace /home/furbuild/furrbyte-workspace --jobs 20

# M1.3 single-step rerun
./bootstrap/scripts/build-temp-tools.sh --workspace /home/furbuild/furrbyte-workspace --step xz-temp --jobs 20

# M1.3 Stage 1 ELF, symlink, .la-cleanup & target-loader verification
./bootstrap/scripts/verify-temp-tools.sh --workspace /home/furbuild/furrbyte-workspace
```

---

## 2. Provisioning an `x86_64` Linux Build Host from Windows 11

Compiling Binutils, GCC, glibc, Linux, systemd, and booting QEMU/OVMF **cannot** execute natively on Windows 11. On this workstation (`AMD Ryzen 9 9900X`, `64 GiB RAM`, `D:`/`E:` >200 GiB free), provision an `x86_64` Linux build environment before starting M1.1/M1.2:

### Recommended Option A: Dedicated Linux VM or WSL2 (`ext4` native disk on `D:` or `E:`)

1. Install an `x86_64` Linux distribution (e.g., Debian 12/13 or Ubuntu 24.04 LTS) inside WSL2 (storing its `.vhdx` on `D:` or `E:` rather than `C:`, which has limited free space) or in a dedicated Linux VM.
2. **Keep `$FURRBYTE_WORKSPACE` inside Linux `ext4`** (e.g., `~/furrbyte-workspace`), **never** on `/mnt/c` or `/mnt/d` (NTFS mounts break POSIX permissions, symlinks, and compilation performance).
3. Install host build tools inside the Linux builder:
   - Essential LFS tools: `bash`, `binutils`, `bison`, `coreutils`, `diffutils`, `findutils`, `gawk`, `gcc`, `g++`, `grep`, `gzip`, `m4`, `make`, `patch`, `perl`, `python3`, `sed`, `tar`, `texinfo`, `xz-utils`, `curl`, `gnupg`
   - Ensure `/bin/sh` points to `bash` (on Debian/Ubuntu, configure `dash` non-default or verify `/bin/sh -> bash` per LFS requirement)
   - Rootless image & QEMU tools: `fdisk`/`util-linux`, `dosfstools`, `mtools`, `e2fsprogs`, `qemu-system-x86`, `ovmf`
4. Run `./bootstrap/scripts/prepare-host.sh --workspace ~/furrbyte-workspace` and confirm zero `FAIL` checks.

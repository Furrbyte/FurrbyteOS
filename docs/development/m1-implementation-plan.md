# M1 Implementation Plan (`Furrbyte Bootstrap — M1`)

**Objective:** Produce a minimal, independently built, UEFI-bootable `x86_64` Furrbyte Linux console system booted and verified under QEMU/OVMF.

**Status:** **Completed & Verified (`M1.0`–`M1.6`)** on 2026-12-02.

---

## Sub-Milestones & Gates

### M1.0 — Engineering Foundation (**Completed**)
- **Scope:** Monorepo layout, ADRs (`ADR-0001`–`ADR-0006`), unresolved questions register, pinned version source manifest (`sources.lock`), M1 build DAG (`m1-build-plan.toml`), build environment spec, `furrbyte_build` CLI (`host-check`, `workspace-check`, `manifest-check`, `verify-sources`), unit/integration tests, and CI workflow.
- **Gate:** `pytest` passes all unit/integration tests; `manifest-check` validates 70 sources and acyclic 99-step DAG; `host-check` and `verify-sources` fail closed on non-Linux hosts or unpinned manifests; `workspace-check` rejects repository/host system paths.

### M1.1 — Host Environment & Cryptographic Source Pinning (**Completed**)
- **Inputs:** Provisioned `x86_64` Linux build host (WSL2 Debian 13 `furrbyte-builder` on `E:`, `20 vCPU` / `32GB RAM`, rootless `podman`), audited upstream GPG public keys under `bootstrap/manifests/keyrings/*.asc`.
- **Gate:** `furrbyte_build host-check` (`PASS=38/WARN=0/FAIL=0`), `verify-sources --verify-signatures` (`70/70` SHA-256 + `55/55` OpenPGP signatures), `manifest-check --require-all-pinned` exited `0`.

### M1.2 — Cross-Toolchain (`bootstrap-toolchain`, Stage 0, **Completed**)
- **Scope:** `binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1` via `build-toolchain.sh` and `verify-toolchain.sh`.
- **Verified:** Target triplet `x86_64-furrbyte-linux-gnu`, `PT_INTERP=/lib64/ld-linux-x86-64.so.2`, pure Stage 0 `verify-toolchain.sh` `PASS=13/WARN=0/FAIL=0`.

### M1.3 — Temporary Tools & Native Base System (`cross-temp-tools`, `chroot-temp-tools`, `base-system`, **Completed**)
- **Scope:**
  - Stage 1 (17 packages LFS Ch. 6): `build-temp-tools.sh`, `verify-temp-tools.sh` (`PASS=14/WARN=0/FAIL=0`), explicit `--stage1-compat` report (`PASS=11/WARN=0/FAIL=0`), checkpoint `stage1-sysroot.tar.xz`.
  - Stage 2 (6 packages LFS Ch. 7 + `/tools` removal): rootless `podman unshare` + private mount/pid namespace chroot (`verify-chroot-env.sh` `PASS=5/FAIL=0`), native `/usr/bin/gcc`/`g++` C/C++/exceptions/`-pthread` checks pre- and post-cleanup (`PASS=5/FAIL=0`), checkpoint `stage2-sysroot.tar.xz`.
  - Stage 3 (68 packages LFS Ch. 8): `build-base-system.sh` with per-package file-diff manifests (`manifests/stage3/files/*.files.json`), upstream test reports (`35 passed`, `python` PGO, `3 skipped-missing-dejagnu`, `4 known-chroot-deviations`, `2 has-failures` inspected), `verify-base-system.sh` (`PASS=3/FAIL=0`), `verify-native-compiler.sh --stage stage3` (`PASS=5/FAIL=0`), checkpoint `stage3-base-system.tar.xz`.

### M1.4 — Kernel & Init Configuration (`linux-kernel`, `rootfs-config`, **Completed**)
- **Scope:** Linux `6.18.10-furrbyte` compiled from `system/kernel/m1-x86_64.config`, systemd default `multi-user.target`, `getty@tty1` & `serial-getty@ttyS0`, `/etc/os-release`, unprivileged `furuser` (`uid=1000`), and GRUB `2.14` `x86_64-efi` payload (`/boot/efi-bootx64.efi`).

### M1.5 — UEFI Boot Image (`uefi-disk-image`, **Completed**)
- **Scope:** Rootless GPT image construction via `podman unshare`, `mtools`, `mke2fs -d`, `e2fsck -fn`, `sfdisk` (`artifacts/m1.5/furrbyte-m1-x86_64.img` `5.48 GiB`: `128M EFI System` + `5.4G Linux filesystem` + `.sha256`).

### M1.6 — Automated QEMU/OVMF Verification (`tests/boot/verify_qemu_boot.py`, **Completed**)
- **Scope:** Automated UEFI OVMF+KVM boot with full serial console logging (`logs/m1.6/qemu-boot-serial.log`), `verify-boot.sh` verified all `10/10` assertions: UEFI -> GRUB -> Kernel -> systemd PID 1 -> `furrbyte login:` -> unprivileged `furuser` login -> `bash`/coreutils -> `systemctl --failed` (`0` loaded units) -> zero critical `dmesg` -> full `systemctl reboot` cycle -> `systemctl poweroff` (`rc=0`).

---

## M1 Strict Completion Checklist (Section 3.4)

- [x] System builds cleanly from pinned upstream sources (`70/70` pinned, `55/55` OpenPGP signatures verified)
- [x] Built with Furrbyte's own cross-toolchain (`x86_64-furrbyte-linux-gnu`) and native Stage 2/3 `/usr/bin/gcc` (`15.2.0`)
- [x] All source versions & SHA-256 hashes pinned and verified in `sources.lock`
- [x] Boots in QEMU via UEFI (OVMF) and GRUB (`GNU GRUB 2.14`)
- [x] Linux kernel (`6.18.10-furrbyte`) boots cleanly without critical errors (`dmesg --level=emerg,alert,crit` empty)
- [x] `systemd` runs as PID 1 without critical unit failures (`0 loaded units listed`)
- [x] Login console is presented (`ttyS0` / `tty1`)
- [x] Unprivileged user login (`furuser`, `uid=1000`) succeeds interactively/automatically
- [x] `bash` (`5.3.0`) and core system utilities execute properly, plus `systemctl reboot` and `systemctl poweroff` verified
- [x] Build logs, test outputs, system manifests, checkpoints, and documented known limitations saved

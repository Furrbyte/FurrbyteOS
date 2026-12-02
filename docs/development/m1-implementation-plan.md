# M1 Implementation Plan (`Furrbyte Bootstrap — M1`)

**Objective:** Produce a minimal, independently built, UEFI-bootable `x86_64` Furrbyte Linux console system booted and verified under QEMU/OVMF.

---

## Sub-Milestones & Gates

### M1.0 — Engineering Foundation (**Current**)
- **Scope:** Monorepo layout, ADRs, unresolved questions register, pinned version source manifest (`sources.lock`), M1 build DAG (`m1-build-plan.toml`), build environment spec, `furrbyte_build` CLI (`host-check`, `workspace-check`, `manifest-check`, `verify-sources`), unit/integration tests, and CI workflow.
- **Gate:** `pytest` passes all unit/integration tests; `manifest-check` validates 70 sources and acyclic 88-step DAG; `host-check` and `verify-sources` fail closed on non-Linux hosts or unpinned manifests; `workspace-check` rejects repository/host system paths.

### M1.1 — Host Environment & Cryptographic Source Pinning
- **Inputs:** Provisioned `x86_64` Linux build host (WSL2/VM/CI), audited upstream GPG public keys under `bootstrap/manifests/keyrings/*.asc`.
- **Work:**
  1. Run `furrbyte_build host-check` on the Linux builder until all required build tools pass.
  2. Download upstream archives into external `$FURRBYTE_WORKSPACE/sources`, verify GPG signatures (or documented upstream provenance for unsigned archives), compute real SHA-256 checksums, and update `bootstrap/manifests/sources.lock` (`verification_status = "pinned"`).
- **Gate:** `furrbyte_build verify-sources --sources-dir "$FURRBYTE_WORKSPACE/sources" --verify-signatures` exits `0`; `manifest-check --require-all-pinned` exits `0`.

### M1.2 — Cross-Toolchain (`bootstrap-toolchain` & `cross-temp-tools`)
- **Inputs:** Pinned/verified `sources.lock`, initialized `$FURRBYTE_WORKSPACE`, sanitized `env -i` wrapper.
- **Work:** Implement and test `bootstrap/scripts/build-toolchain.sh` and `verify-toolchain.sh`:
  - `binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1`.
  - Cross-compiled temp tools (`m4` through `gcc-pass2`).
- **Automated Tests:** Compiler target architecture (`x86_64-furrbyte-linux-gnu-gcc -dumpmachine`), `readelf -l` confirming interpreter resolves to `/lib64/ld-linux-x86-64.so.2`, dummy C/C++ compile + link smoke tests.

### M1.3 — Base System (`chroot-temp-tools` & `base-system`)
- **Inputs:** Verified Stage 0/1 cross-toolchain.
- **Work:** Build chroot temp tools and full native `base-system` packages inside isolated chroot/user-namespace rootfs, ending with `systemd 259.1`, `dbus`, `shadow`, `util-linux`, `e2fsprogs`, `procps-ng`, and `grub-efi`.
- **Automated Tests:** Rootfs FHS structure verification, required executables presence, dynamic library audit confirming zero host paths (`readelf -d` / `ldd`).

### M1.4 — Kernel & Init Configuration (`linux-kernel`, `rootfs-config`)
- **Inputs:** Linux `6.18.10` LTS source, deterministic M1 Kconfig fragment, `/etc` & `systemd` unit configuration under `system/`.
- **Work:** Compile `vmlinuz-6.18.10-furrbyte`, configure `systemd` default `multi-user.target`, serial console (`ttyS0`) + virtual console (`tty1`), FHS `/etc/os-release`, and unprivileged test user account.
- **Automated Tests:** `vmlinuz` ELF/bzImage validation, systemd unit/preset verification (`systemd-analyze verify` if available or unit dependency audit).

### M1.5 — UEFI Boot Image (`uefi-disk-image`)
- **Inputs:** Built rootfs, `vmlinuz`, GRUB `2.14` EFI binary (`BOOTX64.EFI`).
- **Work:** Construct GPT disk image rootlessly (`sfdisk`, `mkfs.vfat`, `mcopy`, `mke2fs -d`) with FAT32 ESP + ext4 rootfs and `grub.cfg`.
- **Automated Tests:** GPT partition layout validation, ESP `\EFI\BOOT\BOOTX64.EFI` presence check, ext4 rootfs integrity check (`e2fsck -n`).

### M1.6 — Automated QEMU/OVMF Verification (`tests/boot/`)
- **Inputs:** M1 GPT disk image, `qemu-system-x86_64`, OVMF UEFI firmware.
- **Work:** Boot VM headless with serial console log capture, assert UEFI -> GRUB -> Kernel -> systemd PID 1 -> login prompt, execute automated login as unprivileged user, verify `bash` and GNU coreutils commands, check `systemctl --failed` and kernel `dmesg` for critical errors, emit build artifact inventory manifest and SHA-256 report.

---

## M1 Strict Completion Checklist (Section 3.4)

Milestone M1 is **not complete** until **every** item below passes with saved logs:
- [ ] System builds cleanly from pinned upstream sources
- [ ] Built with Furrbyte's own cross-toolchain (`x86_64-furrbyte-linux-gnu`)
- [ ] All source versions & SHA-256 hashes pinned and verified in `sources.lock`
- [ ] Boots in QEMU via UEFI (OVMF) and GRUB
- [ ] Linux kernel boots cleanly without critical errors
- [ ] `systemd` runs as PID 1 without critical unit failures
- [ ] Login console is presented (`ttyS0` / `tty1`)
- [ ] Unprivileged user login succeeds interactively/automatically
- [ ] `bash` and core system utilities execute properly
- [ ] Build logs, test outputs, system manifest, and documented known limitations saved

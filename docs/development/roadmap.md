# Furrbyte Linux — Project Roadmap

| Milestone | Name | Scope & Target Result | Status |
| --- | --- | --- | --- |
| **M1** | **Bootstrap** | Independent minimal `x86_64` console Linux (cross-toolchain, base systemd rootfs, Linux kernel, GRUB UEFI, QEMU/OVMF login verification) | **Complete — Implemented & Tested (M1.0–M1.6)** |
| **M2** | **Build Infrastructure** | Automated recipe runner, chroot/namespace sandbox, build cache, CI artifact builds | Planned — Next |
| **M3** | **`furpkg`** | Native package manager (`furpkg`, `furbuild`, `furverify`), `.fur` format, transactional install/rollback | Design spec drafted — Planned |
| **M4** | **Repository** | Native signed package repository (`furrepo`, Ed25519 metadata, replay protection) | Design spec drafted — Planned |
| **M5** | **Security Core** | Kernel hardening (KSPP), MAC policy (SELinux/AppArmor), seccomp/namespaces, LUKS2 key management | Planned — Not implemented |
| **M6** | **Networking & Privacy** | NetworkManager, hardened DNS, `Everyday` / `Privacy` / `Isolated` profiles | Planned — Not implemented |
| **M7** | **Desktop** | Upstream KDE Plasma 6, Wayland, Qt 6, SDDM, PipeWire, Furrbyte theme | Planned — Not implemented |
| **M8** | **Installer** | UEFI + GPT + LUKS2 + Btrfs installer with profile selection and verification | Planned — Not implemented |
| **M9** | **Live ISO** | Bootable UEFI Live ISO environment | Planned — Not implemented |
| **M10** | **Alpha** | Integrated, verified first Alpha distribution release | Planned — Not implemented |

---

## M1 Internal Breakdown (All Sub-Milestones Complete)

| Sub-Milestone | Deliverable | Status |
| --- | --- | --- |
| **M1.0** | Monorepo structure, ADRs, `sources.lock` (versions/URLs), `m1-build-plan.toml` DAG, `furrbyte_build` validation & fail-closed verification CLI, tests, CI baseline | **Implemented & Tested** |
| **M1.1** | `x86_64` Linux build host provisioning (WSL2 Debian 13 `furrbyte-builder` on `E:` + rootless Podman) + audited upstream public keyrings + pinned SHA-256 checksums | **Implemented & Tested** (`prepare-host.sh` `PASS=38/WARN=0/FAIL=0`, rootless `podman 5.4.2`, ext4 workspace, `70/70` sources & `55/55` OpenPGP sigs verified) |
| **M1.2** | Stage 0 cross-toolchain bootstrap (`binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1`, `build-toolchain.sh`, `verify-toolchain.sh`) | **Implemented & Tested** (5/5 steps built in `$LFS/tools` + sysroot; `verify-toolchain.sh` `PASS=13, WARN=0, FAIL=0`) |
| **M1.3** | Stage 1 temporary tools (`m4-temp`..`xz-temp`, `binutils-pass2`, `gcc-pass2`; 17 packages per LFS Ch. 6) + checkpoint `stage1-sysroot.tar.xz` (`945M`, restore-tested `11138/11138`) | **Implemented & Tested** (`verify-temp-tools.sh` `PASS=14, WARN=0, FAIL=0`, `--stage1-compat` `PASS=11, WARN=0, FAIL=0`) |
| **M1.3+ (Stage 2)** | Stage 2 rootless user/mount-namespace chroot temp tools (`gettext-temp`..`util-linux-temp`, 6 packages per LFS Ch. 7 + `/tools` removal) + checkpoint `stage2-sysroot.tar.xz` (`579M`, restore-tested `19143/19143`) | **Implemented & Tested** (`verify-chroot-env.sh` `PASS=5/FAIL=0`, `verify-native-compiler.sh` `PASS=5/FAIL=0` pre- and post-cleanup) |
| **M1.3+ (Stage 3)** | Stage 3 native `base-system` (68 packages per LFS Ch. 8, per-package file manifests, upstream test accounting) + checkpoint `stage3-base-system.tar.xz` (`1.1G`, restore-tested `44193/44193`) | **Implemented & Tested** (`verify-base-system.sh` `PASS=3/FAIL=0`, `verify-native-compiler.sh --stage stage3` `PASS=5/FAIL=0`) |
| **M1.4** | Linux `6.18.10-furrbyte` kernel build (`system/kernel/m1-x86_64.config`) + minimal rootfs/systemd configuration (`02-rootfs-config.sh`) + GRUB EFI payload | **Implemented & Tested** (`linux-kernel` + `rootfs-config` built and post-checked cleanly) |
| **M1.5** | Rootless GPT/FAT32-ESP/ext4 UEFI disk image generation (`03-uefi-disk-image.sh` via `podman unshare` + `mtools` + `mke2fs -d` + `sfdisk`) | **Implemented & Tested** (`furrbyte-m1-x86_64.img` `5.48 GiB`, GPT `128M EFI System` + `5.4G Linux filesystem`, `e2fsck -fn` PASS, `.sha256` written) |
| **M1.6** | Automated QEMU/OVMF+KVM UEFI boot, unprivileged `furuser` login, `systemd` PID 1, `reboot`, and `poweroff` verification (`tests/boot/verify_qemu_boot.py`) | **Implemented & Tested** (`verify-boot.sh`: `10/10 PASS`, `60/60` pytest passed, serial log & JSON report saved) |

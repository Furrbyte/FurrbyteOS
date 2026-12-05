# Furrbyte Linux — Project Roadmap

| Milestone | Name | Scope & Target Result | Status |
| --- | --- | --- | --- |
| **M1** | **Bootstrap** | Independent minimal `x86_64` console Linux (cross-toolchain, base systemd rootfs, Linux kernel, GRUB UEFI, QEMU/OVMF login verification + M1 test audit) | **Complete — Implemented & Tested (M1.0–M1.6 + M1 Test Audit)** |
| **M2** | **Build Infrastructure** | Automated recipe runner, chroot/namespace sandbox, build cache, Rust `1.93.1` target toolchain bootstrap, CI artifact builds | Five declarative recipes and dependency ordering implemented. Running multi-package builds in dependency order and publishing CI artifacts remain open. |
| **M3** | **`furpkg`** | Native package manager, signed `.fur` format, `apt`-style HTTPS repo sync/upgrade/install + live progress bars | `12/12` Rust tests + CLI/HTTPS repo transaction & ESP kernel/initramfs hook E2E pass |
| **M4** | **Repository** | Native signed package repository (`furrepo`, TUF, Ed25519) | Live HTTPS TUF mirror `https://repo.furrbyte.org` `v56` (`369` packages), sync & root rotation tested |
| **M5** | **Security Core** | Kernel hardening, AppArmor, firewall, LUKS2 | Alpha baseline tested |
| **M6** | **Networking & Privacy** | NetworkManager, DNS, `Everyday` / `Privacy` / `Isolated` profiles | Connectivity and profile enforcement tested |
| **M7** | **Desktop** | KDE Plasma 6, Wayland, Qt 6, SDDM, PipeWire (BlueZ5 + V4L2), UPower, PPD, BlueDevil, UDisks2 | QEMU desktop, Software Center **Update System** & laptop daemons tested |
| **M8** | **Installer** | UEFI + GPT + LUKS2 + Btrfs installer (whole-disk & dual-boot alongside Windows, 4-step EN/RU wizard, Ventoy initramfs, boxed LUKS2 unlock) | Complete — `8/8` Rust unit tests, Dual-Boot (`12/12`), Ventoy USB (`5/5`), GUI Live Autologin/Polkit/Laptop/Flatpak/HTTPS-`furpkg` (`19/19`), and Wipe-Disk (`16/16`) verified in QEMU (**52/52 PASS**) |
| **M9** | **Live ISO** | Bootable UEFI Live ISO environment | Complete — Deterministic Developer Beta 1 ISO with Live SDDM autologin & Ventoy USB ISO-file boot verified byte-reproducible (`49ff84c2...`, `360` `.fur` archives) |
| **M10** | **Alpha** | Integrated first Developer Alpha release | Complete (`RC2 Verified`, `76d8e15d...`, 309 packages, VPS TUF `v37`, SPDX-2.3) |
| **Beta 1** | **Bare-Metal, App Store & Drivers** | Firefox `161.0.1-2`, KDE Discover + Flatpak/Flathub + Portals, NVIDIA 580 open/proprietary + AmneziaWG repo packages, full laptop/PC pack, `sudo 1.9.17p1-1`, HTTPS `furpkg` live progress bars, dual-boot installer | **Verified in QEMU (`52/52 PASS`) + real ASUS TUF NVMe dual-boot** — Live ISO (`49ff84c2...`, `5562 MiB`, `360` `.fur`), HTTPS TUF mirror `https://repo.furrbyte.org` `v56` (`369` pkgs), `furrbyte.org`/`docs.furrbyte.org`/`downloads.furrbyte.org` HTTPS live, kernel `6.18.66-4`, `furpkg 0.1.0-8`, `furrbyte-installer-ui 0.2.0-11`; broader hardware testing & Secure Boot/TPM2/full CVE tracking remain open |
| **Desktop readiness** | **Everyday workflows** | Find and update apps through both stores. Work with documents, PDFs, media, photos, and archives. Repeat after reboot. | Native desktop group and searchable repository catalog implemented. See the [everyday workflow checks](daily-use.md#desktop-release-checks). |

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
| **M1.6** | Automated QEMU/OVMF+KVM UEFI boot, unprivileged `furuser` login, `systemd` PID 1, `reboot`, and `poweroff` verification (`tests/boot/verify_qemu_boot.py`) | **Implemented & Tested** (`verify-boot.sh`: `10/10 PASS`, serial log & JSON report saved) |

---

## M2 Internal Breakdown (Minimal Package Pipeline & Rust `1.93.1` Toolchain Ready)

| Deliverable | Scope & Verification | Status |
| --- | --- | --- |
| **M1 Targeted Test Audit (`m1-test-audit.md`)** | Separated `test-sources.lock` (`tcl 8.6.17`, `expect 5.45.4` + gcc15 patch, `dejagnu 1.6.3`; `4/4 PASS` sig-verified); `libffi 3.5.2` (`2460/0`), `Binutils 2.46.0` (`binutils`/`gas`/`ld` `0` unexpected fails, `gprofng` `tmpdir/gp-gmon` `1` fail), `GCC 15.2.0` (`g++` `248538/0`, `gcc` `211470/33`, `libstdc++` `19099/4` documented); Stage 3 deviations (`glibc`, `systemd`, `attr`, `acl`, `perl`, `tar`) retested in chroot & live QEMU (`6/7` systemd in QEMU, `glibc` `11/14` chroot + `2` QEMU PASS, `attr`/`acl`/`tar`/`Net-Ping` PASS) | **Implemented & Tested** |
| **Minimal M2 Package Pipeline (`m2_builder.py`)** | `fetch-package-sources`, `build-package`, `compare-m2-builds`, `build/scripts/build-package.sh`, and `packages/core/gzip/{recipe.toml,build.sh}`; verified offline `--net` + ro-rootfs sandbox, cache hit, bit-for-bit reproducibility (`31/31` identical, SHA-256 `d90df66d...`), normalized `(0:0)` ownership, and fail-closed risk checks | **Implemented & Tested (`gzip 1.14` MVP)** |
| **Rust `1.93.1` Target Toolchain (`rust-sources.lock`)** | `curl 8.18.0`, `cmake 4.2.3`, `rustc 1.93.1-src`, and `stage0 1.92.0` (`rustc`/`rust-std`/`cargo`) cryptographically pinned (`6/6 PASS`), built completely offline in isolated Stage 3 work rootfs, ELF/DSO-audited (`/lib64/ld-linux-x86-64.so.2`), archived (`furrbyte-rustc-1.93.1-x86_64.tar.xz`), and verified with vendored `tests/rust-smoke/` compiled `--frozen --offline` and executed as `furuser` in live Furrbyte QEMU (`FURRBYTE_RUST_SMOKE_OK os=furrbyte threads=4 sum=10000 crc32=a82763ec`) | **Implemented & Tested** |
| **Full M2 Package DAG & CI Artifact Publishing** | Build recipes against the outputs of their declared dependencies and publish the resulting artifacts in CI | The resolver orders bzip2, gzip, xz, zlib and file. Batch execution and CI publication remain open. |

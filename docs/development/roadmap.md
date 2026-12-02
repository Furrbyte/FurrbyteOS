# Furrbyte Linux — Project Roadmap

| Milestone | Name | Scope & Target Result | Status |
| --- | --- | --- | --- |
| **M1** | **Bootstrap** | Independent minimal `x86_64` console Linux (cross-toolchain, base systemd rootfs, Linux kernel, GRUB UEFI, QEMU/OVMF login verification) | **In progress — M1.0–M1.3 Stage 1 Complete** (Stage 2 chroot & M1.4–M1.6 Not implemented) |
| **M2** | **Build Infrastructure** | Automated recipe runner, chroot/namespace sandbox, build cache, CI artifact builds | Planned — Not implemented |
| **M3** | **`furpkg`** | Native package manager (`furpkg`, `furbuild`, `furverify`), `.fur` format, transactional install/rollback | Design spec drafted — Not implemented |
| **M4** | **Repository** | Native signed package repository (`furrepo`, Ed25519 metadata, replay protection) | Design spec drafted — Not implemented |
| **M5** | **Security Core** | Kernel hardening (KSPP), MAC policy (SELinux/AppArmor), seccomp/namespaces, LUKS2 key management | Planned — Not implemented |
| **M6** | **Networking & Privacy** | NetworkManager, hardened DNS, `Everyday` / `Privacy` / `Isolated` profiles | Planned — Not implemented |
| **M7** | **Desktop** | Upstream KDE Plasma 6, Wayland, Qt 6, SDDM, PipeWire, Furrbyte theme | Planned — Not implemented |
| **M8** | **Installer** | UEFI + GPT + LUKS2 + Btrfs installer with profile selection and verification | Planned — Not implemented |
| **M9** | **Live ISO** | Bootable UEFI Live ISO environment | Planned — Not implemented |
| **M10** | **Alpha** | Integrated, verified first Alpha distribution release | Planned — Not implemented |

---

## M1 Internal Breakdown

| Sub-Milestone | Deliverable | Status |
| --- | --- | --- |
| **M1.0** | Monorepo structure, ADRs, `sources.lock` (versions/URLs), `m1-build-plan.toml` DAG, `furrbyte_build` validation & fail-closed verification CLI, tests, CI baseline | **Implemented & Tested** |
| **M1.1** | `x86_64` Linux build host provisioning (WSL2 Debian on `E:` + rootless Podman) + audited upstream public keyrings + pinned SHA-256 checksums | **Implemented & Tested** (WSL2 Debian 13 `furrbyte-builder` on `E:\FurrbyteLinux\wsl`, `prepare-host.sh` `PASS=38/WARN=0/FAIL=0`, rootless `podman 5.4.2`, ext4 `/home/furbuild/furrbyte-workspace`, `70/70` sources & `55/55` GPG sigs verified inside Linux, `40/40` `pytest` passed on Linux & Windows) |
| **M1.2** | Stage 0 cross-toolchain bootstrap (`binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1`, `build-toolchain.sh`, `verify-toolchain.sh`) | **Implemented & Tested** (all 5 LFS 13.0-systemd Ch. 5 steps built in `$LFS/tools` + sysroot; `verify-toolchain.sh` `PASS=13, WARN=0, FAIL=0`; `46/46` `pytest` passed on Linux & Windows) |
| **M1.3** | Stage 1 temporary tools (`m4-temp`..`xz-temp`, `binutils-pass2`, `gcc-pass2`; `build-temp-tools.sh`, `verify-temp-tools.sh`) per LFS Ch. 6 | **Implemented & Tested** (all 17 Ch. 6 packages built; `verify-temp-tools.sh` `PASS=14, WARN=0, FAIL=0`; 19 ELFs & target-loader verified; `50/50` `pytest` passed) |
| **M1.3+ (Next)** | Stage 2 chroot temporary tools (`gettext-temp`..`util-linux-temp` per LFS Ch. 7) & Stage 3 base system (`systemd`, `bash`, `coreutils`, `grub-efi`, etc.) | Not implemented — Next |
| **M1.4** | Linux `6.18.10` kernel build + minimal rootfs/systemd configuration | Not implemented |
| **M1.5** | Rootless GPT/ESP/ext4 UEFI disk image generation | Not implemented |
| **M1.6** | Automated QEMU/OVMF UEFI boot & unprivileged user login verification | Not implemented |

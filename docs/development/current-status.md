# Current Project Status

**Milestone:** `M1.3 — Stage 1 Temporary Tools (Complete — Implemented & Tested; ready for Stage 2 chroot Chapter 7)`  
**Last Verified:** 2026-12-02 (WSL2 Debian GNU/Linux 13 trixie `6.6.87.2-microsoft-standard-WSL2 x86_64`, `20 vCPU` / `32GB RAM`, Python `3.13.5`, `pytest 8.3.5`, `gpg 2.4.7`, `podman 5.4.2`; Windows 11 Pro `10.0.26300` `AMD64`, Python `3.14.0`, `pytest 9.1.1`)

---

## 1. Status Legend

- **Implemented:** Code, manifests, or documentation exist in the repository for their stated scope.
- **Tested:** Verified by running automated tests or CLI checks after final edits with observed results.
- **Partially implemented:** Part of the milestone is implemented and tested, while another required prerequisite remains blocked or unfinished.
- **Planned:** Documented design/roadmap only; no executable implementation exists.
- **Not implemented:** Not started.

---

## 2. Subsystem & Deliverable Matrix

| Component / Deliverable | Status | Observed Evidence |
| --- | --- | --- |
| Monorepo directory hierarchy & Git hygiene (`.gitattributes`, `.gitignore`, governance, CI workflow) | **Implemented** | All 14 top-level subsystem trees + `.github/` created; all text files verified LF (`\n`) |
| Architecture, ADR (`ADR-0001`–`ADR-0006`), Threat Model, Packaging Specs, M1/M1.2 Plans (`docs/`) | **Implemented** | Added `ADR-0005` (WSL2 Debian on `E:` + Podman), `ADR-0006` (provenance & historical keys), `m1.2-cross-toolchain-plan.md`, Q1/Q7 resolved |
| Source manifest (`bootstrap/manifests/sources.lock`) | **Implemented & Tested** | `70/70` LFS 13.0-systemd sources pinned (`sha256`, `provenance_*`, `gpg_fingerprint`); `manifest-check --require-all-pinned` exited `0` |
| Audited upstream public keyrings (`bootstrap/manifests/keyrings/*.asc`) | **Implemented & Tested** | `48` primary OpenPGP public keys across `kernel-org.asc` (6), `gnu-maintainers.asc` (26), `upstream-releases.asc` (16); zero private keys |
| Full cryptographic source verification (`verify-sources --verify-signatures`) | **Implemented & Tested (PASS)** | Exited `0` inside WSL2 Debian (`gpg 2.4.7` on ext4 `/home/furbuild/furrbyte-workspace/sources`) and Windows: `70/70` SHA-256 verified, `55/55` OpenPGP signatures verified (`49` `gpg-detached`, `6` `gpg-tar-sign`; `52` `GOODSIG` + `3` audited `EXPKEYSIG` with `sig_ts < key_exp_ts`), `15` alternative provenance verified |
| M1 dependency DAG (`build/manifests/m1-build-plan.toml`) | **Implemented & Tested** | 5 stages, 99 steps, acyclic, zero orphan sources (`validate-manifests.sh --require-all-pinned --print-order` exited `0`) |
| `furrbyte_build` (`host-check`, `workspace-check`, `manifest-check`, `verify-sources`, `fetch-sources`) | **Implemented & Tested** | Pure Python 3.11+ stdlib package under `build/engine/furrbyte_build/` |
| Automated unit & integration tests (`tests/unit/`, `tests/integration/`) | **Implemented & Tested** | Linux WSL2 Debian: **50 passed** (`EXIT 0`, real POSIX symlinks); Windows: **50 passed** (`EXIT 0`, `0` failed, `0` skipped) |
| External workspace isolation (`E:\FurrbyteLinux\workspace` & ext4 `/home/furbuild/furrbyte-workspace`) | **Implemented & Tested** | Valid ext4 workspace (`furbuild`): `EXIT 0` (`118G` VHDX on `E:`, `108G` free, all 10 subdirs + `125` verified source files); repo path rejected (`EXIT 2`); root UID `0` rejected (`EXIT 2`) |
| WSL2 Debian 13 build host (`furrbyte-builder` on `E:\FurrbyteLinux\wsl`) & `systemd` + swap (`E:\FurrbyteLinux\swap.vhdx`) | **Implemented & Tested** | Installed on NVMe `E:` (`ext4.vhdx`, `systemd=true`, `20 vCPU` / `32GB RAM` via `.wslconfig`, user `furbuild` uid `1000` in group `kvm`, `/bin/sh -> bash`, `/usr/bin/awk -> gawk`, `/usr/bin/yacc -> bison.yacc`, `/dev/kvm` R/W, OVMF `/usr/share/OVMF/OVMF_CODE_4M.fd`) |
| Linux build host readiness & rootless Podman runtime (`prepare-host.sh`, `podman info`) | **Implemented & Tested (PASS)** | Inside WSL2 Debian as `furbuild`: `prepare-host.sh` exited `0` (`PASS=38, WARN=0, FAIL=0, SKIP=0`); rootless `podman 5.4.2` (`rootless=true`, `cgroupMgr=systemd`, `cgroupsVer=v2`, `oci=crun`, `storage=overlay`, `net=netavark`) & `podman unshare id` exited `0` |
| M1.2 cross-toolchain bootstrap (`binutils 2.46.0`, `gcc 15.2.0` + `gmp`/`mpfr`/`mpc`, `linux-api-headers 6.18.10`, `glibc 2.43` + `glibc-fhs-1.patch`, `libstdc++ 15.2.0`) | **Implemented & Tested (PASS)** | Built & installed unprivileged into `/home/furbuild/furrbyte-workspace/rootfs` (`$LFS/tools` + sysroot) via `build-toolchain.sh` (LFS 13.0-systemd Ch. 5); `verify-toolchain.sh` exited `0` (`PASS=13, WARN=0, FAIL=0`) |
| M1.3 Stage 1 temporary tools (`m4-temp`..`xz-temp`, `binutils-pass2`, `gcc-pass2`; 17 packages per LFS 13.0-systemd Ch. 6) | **Implemented & Tested (PASS)** | Built & installed unprivileged into `/home/furbuild/furrbyte-workspace/rootfs` via `build-temp-tools.sh`; idempotency (`17 SKIPPED`) & `--step xz-temp` / `gcc-pass2` rerun `EXIT 0`; `verify-temp-tools.sh` exited `0` (`PASS=14, WARN=0, FAIL=0`: 19 ELFs verified `PT_INTERP=/lib64/ld-linux-x86-64.so.2`, 100% sysroot DSOs, `gcc-pass2` `Thread model: posix`, `0` forbidden `.la`/`.a`) |
| Stage 2 chroot temporary tools (`gettext-temp`..`util-linux-temp`, LFS Ch. 7), Stage 3 base system, kernel `6.18.10`, UEFI image | **Not implemented** | Next: Stage 2 chroot/userns tools (LFS Ch. 7); base system & kernel follow |
| QEMU/OVMF boot & login tests (`tests/boot/`) | **Not implemented** | Scheduled for **M1.6** |
| Build sandbox (`build/sandbox/`), `furpkg`, MAC/LUKS2 security, privacy profiles, KDE Plasma 6, installer, Live ISO | **Planned / Not implemented** | Milestones **M2–M9** |

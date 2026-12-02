# Current Project Status

**Milestone:** `M1 — Bootstrap Complete (M1.0–M1.6 Implemented & Tested; ready for M2 Build Infrastructure & M3 furpkg)`  
**Last Verified:** 2026-12-02 (WSL2 Debian GNU/Linux 13 trixie `6.6.87.2-microsoft-standard-WSL2 x86_64`, `20 vCPU` / `32GB RAM`, Python `3.13.5`, `pytest 8.3.5`, `gpg 2.4.7`, `podman 5.4.2`; Windows 11 Pro `10.0.26300` `AMD64`, Python `3.14.0`, `pytest 9.1.1`)

---

## 1. Status Legend

- **Implemented:** Code, manifests, or documentation exist in the repository for their stated scope.
- **Tested:** Verified by running automated tests or CLI checks after final edits with observed results.
- **Partially implemented:** Part of the milestone is implemented and tested, while another required prerequisite remains planned for a later milestone.
- **Planned:** Documented design/roadmap only; no executable implementation exists.
- **Not implemented:** Not started.

---

## 2. Subsystem & Deliverable Matrix (M1 Verified)

| Component / Deliverable | Status | Observed Evidence |
| --- | --- | --- |
| Monorepo directory hierarchy & Git hygiene (`.gitattributes`, `.gitignore`, governance, CI workflow) | **Implemented & Tested** | All 14 top-level subsystem trees + `.github/` created; all repository text files verified LF (`\n`, `0` CRLF); all `.sh` pass `bash -n` |
| Architecture, ADR (`ADR-0001`–`ADR-0006`), Threat Model, Packaging Specs, M1/M1.2/M1.3 Plans (`docs/`) | **Implemented** | `ADR-0001`–`ADR-0006`, `m1.2-cross-toolchain-plan.md`, `m1.3-temp-tools-plan.md`, Q1/Q7 resolved |
| Source manifest (`bootstrap/manifests/sources.lock`) & public keyrings (`*.asc`) | **Implemented & Tested** | `70/70` LFS 13.0-systemd sources pinned; `48` primary OpenPGP keys across `kernel-org.asc` (6), `gnu-maintainers.asc` (26), `upstream-releases.asc` (16); `manifest-check --require-all-pinned` exited `0` |
| Full cryptographic source verification (`verify-sources --verify-signatures`) | **Implemented & Tested (PASS)** | WSL2 `furbuild` (`gpg 2.4.7`): `70/70` SHA-256 verified, `55/55` OpenPGP signatures verified (`49` `gpg-detached`, `6` `gpg-tar-sign`; `52` `GOODSIG` + `3` audited `EXPKEYSIG` with `sig_ts < key_exp_ts`), `15` documented alternative provenance |
| M1 dependency DAG (`build/manifests/m1-build-plan.toml`) | **Implemented & Tested** | `5` stages, `99` steps, acyclic, zero orphan sources; all `99/99` step recipes marked `implemented` (`validate-manifests.sh --require-all-pinned` exited `0`) |
| `furrbyte_build` engine (`build/engine/furrbyte_build/`) | **Implemented & Tested** | Pure Python 3.11+ stdlib package (`host_check`, `workspace`, `manifest`, `verify`, `toolchain`, `temp_tools`, `system_builder`, `cli`) |
| Automated unit & integration tests (`tests/unit/`, `tests/integration/`) | **Implemented & Tested** | Linux WSL2 & Windows: **60 passed** (`EXIT 0`, `0` failed, `0` skipped) |
| External workspace isolation & WSL2 Debian 13 build host (`furrbyte-builder` on `E:`) | **Implemented & Tested** | Ext4 `/home/furbuild/furrbyte-workspace` (`furbuild`, UID `1000`, `20 vCPU`, `32GB RAM`, `8GB swap` on `E:`); `prepare-host.sh` `PASS=38/WARN=0/FAIL=0`; rootless `podman 5.4.2` |
| **M1.2 Stage 0** cross-toolchain (`binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1`) | **Implemented & Tested (PASS)** | `verify-toolchain.sh` (pure Stage 0 without `-lgcc_s` injection): `PASS=13, WARN=0, FAIL=0` (`artifacts/m1.2/verify-toolchain.json`) |
| **M1.3 Stage 1** temp tools (`m4-temp`..`xz-temp`, `binutils-pass2`, `gcc-pass2`; 17 packages LFS Ch. 6) | **Implemented & Tested (PASS)** | `verify-temp-tools.sh`: `PASS=14, WARN=0, FAIL=0` (19 ELFs, target loader, `0` forbidden `.la`/`.a`); explicit `--stage1-compat` check in separate `artifacts/m1.3/verify-toolchain-stage1-compat.json`: `PASS=11, WARN=0, FAIL=0`; checkpoint `stage1-sysroot.tar.xz` (`945M`) restored & verified (`11138/11138` objects) + baseline saved under `artifacts/checkpoints/stage1-baseline/` (`37` files, `SHA256SUMS`) |
| **Stage 2** rootless user/mount-ns chroot & Ch. 7 tools (`gettext-temp`..`util-linux-temp` + `/tools` cleanup) | **Implemented & Tested (PASS)** | `verify-chroot-env.sh`: `PASS=5/FAIL=0` (`uid_map 0->1000`, `/sources` ro, `/dev/pts/0` PTY OK, zero host leaks or stray mounts); `verify-native-compiler.sh` (`--stage stage2` & `--stage stage2-post-cleanup` with `tools_dir_exists=False`): `PASS=5/FAIL=0` (C, C++ stdlib, C++ exceptions, `-pthread` `threads=4 sum=40000`); checkpoint `stage2-sysroot.tar.xz` (`579M`) restored & verified (`19143/19143` objects) |
| **Stage 3** native base system (68 packages LFS Ch. 8) | **Implemented & Tested (PASS)** | `build-base-system.sh`: all `68` steps completed with per-package file-diff manifests under `manifests/stage3/files/*.files.json`; `verify-base-system.sh`: `PASS=3/FAIL=0` (layout & 17 ELFs inspected via target `ld-linux-x86-64.so.2` + `readelf`, 100% target DSOs); `verify-native-compiler.sh --stage stage3`: `PASS=5/FAIL=0`; checkpoint `stage3-base-system.tar.xz` (`1.1G`) restored & verified (`44193/44193` objects) |
| **M1.4 & M1.5 Stage 4** Linux `6.18.10-furrbyte`, systemd rootfs config & rootless GPT/UEFI image | **Implemented & Tested (PASS)** | `system/kernel/m1-x86_64.config`, `bootstrap/recipes/stage4/{01-linux-kernel.sh,02-rootfs-config.sh,03-uefi-disk-image.sh}`; `build-image.sh --jobs 20`: `PASS`; output `/home/furbuild/furrbyte-workspace/artifacts/m1.5/furrbyte-m1-x86_64.img` (`5.5G` / `5.48 GiB`, SHA-256 `c749156d87ada4cb212891bd7590e41754e0323770879e831f36c46a41e0e477`, GPT: `128M EFI System` + `5.4G Linux filesystem`) |
| **M1.6** automated QEMU/OVMF+KVM boot, login, reboot & poweroff (`tests/boot/`) | **Implemented & Tested (PASS)** | `bootstrap/scripts/verify-boot.sh` (`tests/boot/verify_qemu_boot.py`): **10/10 PASS** (`uefi-grub-kernel-systemd-boot1`, `furuser-identity` `uid=1000(furuser)`, `kernel-uname` `6.18.10-furrbyte`, `os-release`, `systemd-pid1`, `basic-commands`, `systemd-zero-failed-units` `0 loaded units`, `kernel-zero-critical-dmesg`, `guest-reboot-cycle`, `guest-poweroff-clean` `rc=0`); artifacts `artifacts/m1.6/verify-boot.json` & `logs/m1.6/qemu-boot-serial.log` |
| Build sandbox/cache (`M2`), `furpkg` (`M3`), signed repo (`M4`), MAC/LUKS2 (`M5`), privacy (`M6`), KDE (`M7`), installer (`M8`), Live ISO (`M9`) | **Planned / Not implemented** | Next roadmap milestones toward developer alpha |

---

## 3. Stage 3 Upstream Test Results & Documented Limitations

Per-package test logs and JSON summaries are stored under `/home/furbuild/furrbyte-workspace/logs/stage3/<step>/upstream-test.log` and `/home/furbuild/furrbyte-workspace/artifacts/stage3/upstream-tests/*.json`:

| Outcome Category | Count | Packages & Verified Notes |
| --- | --- | --- |
| **`passed`** | `35` | `autoconf`, `automake`, `bash`, `bc`, `bison`, `diffutils`, `e2fsprogs`, `expat`, `findutils`, `flex`, `gawk`, `gdbm`, `gettext`, `gmp`, `gperf`, `grep`, `gzip`, `kbd`, `libcap`, `libtool`, `libxcrypt`, `lz4`, `m4`, `make`, `mpc`, `mpfr`, `openssl`, `patch`, `procps-ng`, `psmisc`, `sed`, `texinfo`, `xz`, `zlib`, `zstd` (`exit 0`) |
| **`pgo-profile-tested`** | `1` | `python` (built with `--enable-optimizations`, PGO profile task suite executed cleanly) |
| **`skipped-missing-dejagnu`** | `3` | `binutils`, `gcc`, `libffi` — `tcl`, `expect`, and `dejagnu` are not included in the 70-source M1 `sources.lock`; full DejaGnu suites are deferred until M2 build-infra extensions |
| **`known-chroot-deviations`** | `4` | `attr` (`1 PASS / 1 FAIL`: `test/root/getfattr.test` `trusted.*` xattr requires host `CAP_SYS_ADMIN` unavailable in rootless userns); `acl` (`2 PASS / 7 FAIL`: `cp.test` runs before Stage 3 `50-coreutils` + 6 failures from Stage 1 cross-compiled `bash-temp` `getcwd` `..`-walk across `/build` bind-mount before `31-bash`); `perl` (`1,351,976` assertions / `5 FAIL`: 4 `Net-Ping` ICMP raw-socket tests without `CAP_NET_RAW` + `Pod-Usage` UID 0 / absent `less` pager); `tar` (`222/224 PASS, 2 FAIL`: `222 xattr03.at:28` `trusted.*` and `233 capabs_raw01.at:28` `security.capability` in rootless userns) |
| **`has-failures` (Inspected)** | `2` | `glibc` (`6769 PASS, 14 FAIL, 4 XPASS, 16 XFAIL, 480 UNSUPPORTED, 0 ERROR`: `lint-makefiles`, `posix/tst-dir`, `support/tst-support_descriptors` affected by Stage 1 `bash-temp` `getcwd` across `/build`, plus `elf/tst-{ptr,stack}guard1{,-static}`, `nptl/tst-stackguard1{,-static}`, `io/tst-lchmod`, `localedata/{sort-test,tst-fmon}`, `posix/tst-spawn3{,-pidfd}`); `systemd` (`1708 PASS, 7 FAIL, 26 SKIPPED`: rootless container/mount/netlink/host-`/sys` limitations in `test-mount-util`, `test-mountpoint-util`, `test-execute`, `test-sd-device-monitor`, `test-sd-device`, `test-capability-util`, plus `test-format-table` SIGABRT — runtime `systemd` PID 1 verified `0` failed units inside real QEMU guest) |

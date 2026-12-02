# Current Project Status

**Milestone:** M10 Developer Alpha RC2 Verified (`furrbyte-developer-alpha-rc2-x86_64.iso`)

**Last Verified:** 2026-12-02 (WSL2 Debian GNU/Linux 13 trixie `6.6.87.2-microsoft-standard-WSL2 x86_64`, `20 vCPU` / `32GB RAM`, Python `3.13.5`, `pytest 8.3.5`, `gpg 2.4.7`, `podman 5.4.2`; Windows 11 Pro `10.0.26300` `AMD64`, Python `3.14.0`, `pytest 9.1.1`)

---

## Developer Alpha

- **Deterministic Live ISO:** `furrbyte-developer-alpha-rc2-x86_64.iso` (`4147 MiB` / `4,348,370,944` bytes, SHA-256 `76d8e15d64bb95cd718031435fcfd1082429d37274c9101432cf4a03b1a8966c`) is byte-for-bit reproducible across clean builds with `build-live-iso.py --source-date-epoch 1700000000` (`iso_byte_reproducible: true`, `squashfs_bit_identical: true`, `efiboot_img_bit_identical: true`). See the [Live ISO guide](../../iso/README.md).
- **QEMU CLI + Graphical E2E (`25/25 PASS`):** `verify_m8_m9_live_install.py` (`qemu-m10-rc2-install.json`) verified UEFI Live Plasma 6 Wayland, device serial/size guardrails, write-free dry run, GPT+ESP+LUKS2+Btrfs install of 309 `.fur` packages, wrong/correct passphrase handling, detached Plasma desktop, WirePlumber audio, `Linux 6.18.66-furrbyte-alpha`, `OpenSSL 3.6.5`, `curl 8.23.0`, live VPS 309-package TUF sync + `repo-install`, AppArmor, `nftables`, 0 failed systemd units, and reboot persistence.
- **QEMU Graphical KDE Polkit E2E (`15/15 PASS`):** `verify_m10_gui_polkit.py` (`qemu-m10-gui-polkit-install.json`) verified live KDE Polkit Authentication Agent authorization for `furrbyte-pkg-gui` / `pkexec` privileged verify/sync/remove/reinstall and destructive Qt `furrbyte-installer-ui` installation onto `/dev/vda` -> detached encrypted Plasma boot.
- **Signed TUF Repository & Security Remediation:** All 309 curated signed `.fur` archives are published to the read-only signed VPS mirror (`http://2.27.106.95:8080`, `root=v2`, `targets=v37`, `snapshot=v37`, `timestamp=v37`, zero private keys on VPS). Focused upstream findings (`OpenSSL 3.6.5`, `curl 8.23.0`, `Linux 6.18.66`) are remediated and documented with SPDX-2.3 in [alpha-security-review.md](../security/alpha-security-review.md); full-catalog 309-package CVE tracking and Secure Boot remain scoped for Developer Beta. See the [milestone journal](autonomous-progress.md).

## 1. Status Legend

- **Implemented:** Code, manifests, or documentation exist in the repository for their stated scope.
- **Tested:** Verified by running automated tests or CLI checks after final edits with observed results.
- **Partially implemented:** Part of the milestone is implemented and tested, while another required prerequisite remains planned for a later milestone.
- **Planned:** Documented design/roadmap only; no executable implementation exists.
- **Not implemented:** Not started.

---

## 2. Bootstrap & Toolchain Verification History (M1–M2)

| Component / Deliverable | Status | Observed Evidence |
| --- | --- | --- |
| Monorepo directory hierarchy & Git hygiene (`.gitattributes`, `.gitignore`, governance, CI workflow) | **Implemented & Tested** | All 14 top-level subsystem trees + `.github/` created; all repository text files verified LF (`\n`, `0` CRLF); all `.sh` pass `bash -n` |
| Architecture, ADRs (`ADR-0001`–`ADR-0007`), Threat Model, Packaging Specs, M1 Audit & Plans (`docs/`) | **Implemented** | `ADR-0001`–`ADR-0006` Accepted; `ADR-0007` Accepted (Core Stack & Rust `1.93.1` Toolchain, resolving Q4, while SQLite FS transaction protocol / KDE GUI IPC / M8 installer backend remain Open); [`m1-test-audit.md`](m1-test-audit.md) published |
| Source manifests (`sources.lock`, `test-sources.lock`, `rust-sources.lock`) & keyrings (`*.asc`) | **Implemented & Tested (PASS)** | `sources.lock` (`70/70` + `55/55` OpenPGP sigs), `test-sources.lock` (`4/4` PASS), `rust-sources.lock` (`6/6` PASS); all verified with `verify-sources --verify-signatures`; `manifest-check --require-all-pinned` exited `0` |
| M1 dependency DAG (`build/manifests/m1-build-plan.toml`) | **Implemented & Tested** | `5` stages, `99` steps, acyclic, zero orphan sources; all `99/99` step recipes marked `implemented` (`validate-manifests.sh --require-all-pinned` exited `0`) |
| `furrbyte_build` engine (`build/engine/furrbyte_build/`) | **Implemented & Tested** | Pure Python 3.11+ stdlib package (`host_check`, `workspace`, `manifest`, `verify`, `toolchain`, `temp_tools`, `system_builder`, `m2_builder`, `cli`) |
| Automated unit & integration tests (`tests/unit/`, `tests/integration/`) | **Implemented & Tested** | Linux WSL2 & Windows: **66 passed** (`EXIT 0`, `0` failed, `0` skipped), covering M1 validation, safety checks, and M2 builder unit tests |
| External workspace isolation & WSL2 Debian 13 build host (`furrbyte-builder` on `E:`) | **Implemented & Tested** | Ext4 `/home/furbuild/furrbyte-workspace` (`furbuild`, UID `1000`, `20 vCPU`, `32GB RAM`, `8GB swap` on `E:`); `prepare-host.sh` `PASS=38/WARN=0/FAIL=0`; rootless `podman 5.4.2` |
| **M1.2 Stage 0** cross-toolchain (`binutils-pass1`, `gcc-pass1`, `linux-api-headers`, `glibc-bootstrap`, `libstdc++-pass1`) | **Implemented & Tested (PASS)** | `verify-toolchain.sh` (pure Stage 0 without `-lgcc_s` injection): `PASS=13, WARN=0, FAIL=0` (`artifacts/m1.2/verify-toolchain.json`) |
| **M1.3 Stage 1** temp tools (`m4-temp`..`xz-temp`, `binutils-pass2`, `gcc-pass2`; 17 packages LFS Ch. 6) | **Implemented & Tested (PASS)** | `verify-temp-tools.sh`: `PASS=14, WARN=0, FAIL=0` (19 ELFs, target loader, `0` forbidden `.la`/`.a`); explicit `--stage1-compat` check in separate `artifacts/m1.3/verify-toolchain-stage1-compat.json`: `PASS=11, WARN=0, FAIL=0`; checkpoint `stage1-sysroot.tar.xz` (`945M`) restored & verified (`11138/11138` objects) + baseline saved under `artifacts/checkpoints/stage1-baseline/` (`37` files, `SHA256SUMS`) |
| **Stage 2** rootless user/mount-ns chroot & Ch. 7 tools (`gettext-temp`..`util-linux-temp` + `/tools` cleanup) | **Implemented & Tested (PASS)** | `verify-chroot-env.sh`: `PASS=5/FAIL=0` (`uid_map 0->1000`, `/sources` ro, `/dev/pts/0` PTY OK, zero host leaks or stray mounts); `verify-native-compiler.sh` (`--stage stage2` & `--stage stage2-post-cleanup` with `tools_dir_exists=False`): `PASS=5/FAIL=0` (C, C++ stdlib, C++ exceptions, `-pthread` `threads=4 sum=40000`); checkpoint `stage2-sysroot.tar.xz` (`579M`) restored & verified (`19143/19143` objects) |
| **Stage 3** native base system (68 packages LFS Ch. 8) | **Implemented & Tested (PASS)** | `build-base-system.sh`: all `68` steps completed with per-package file-diff manifests under `manifests/stage3/files/*.files.json`; `verify-base-system.sh`: `PASS=3/FAIL=0` (layout & 17 ELFs inspected via target `ld-linux-x86-64.so.2` + `readelf`, 100% target DSOs); `verify-native-compiler.sh --stage stage3`: `PASS=5/FAIL=0`; checkpoint `stage3-base-system.tar.xz` (`1.1G`) restored & verified (`44193/44193` objects) |
| **M1.4 & M1.5 Stage 4** Linux `6.18.10-furrbyte`, systemd rootfs config & rootless GPT/UEFI image | **Implemented & Tested (PASS)** | `system/kernel/m1-x86_64.config`, `bootstrap/recipes/stage4/{01-linux-kernel.sh,02-rootfs-config.sh,03-uefi-disk-image.sh}`; `build-image.sh --jobs 20`: `PASS`; output `/home/furbuild/furrbyte-workspace/artifacts/m1.5/furrbyte-m1-x86_64.img` (`5.5G` / `5.48 GiB`, SHA-256 `c749156d87ada4cb212891bd7590e41754e0323770879e831f36c46a41e0e477`, GPT: `128M EFI System` + `5.4G Linux filesystem`) |
| **M1.6** automated QEMU/OVMF+KVM boot, login, reboot & poweroff (`tests/boot/`) | **Implemented & Tested (PASS)** | `bootstrap/scripts/verify-boot.sh` (`tests/boot/verify_qemu_boot.py`): **10/10 PASS**; immutable M1 baseline archived at `$WS/artifacts/checkpoints/m1-final-baseline/`; `tests/boot/run_qemu_audit.py` handles disposable guest verification |
| **M1 Targeted Test Audit** (`bootstrap/manifests/test-sources.lock`, `bootstrap/recipes/test-tools/`, `docs/development/m1-test-audit.md`) | **Implemented & Tested (Inspected)** | `libffi 3.5.2` (`2460/0`), `Binutils 2.46.0` (`binutils 346/0`, `gas 2091/0`, `ld 3258/0`, `gprofng 5/1` `tmpdir/gp-gmon`), `GCC 15.2.0` (`g++ 248538/0`, `gcc 211470/33`, `libstdc++ 19099/4`); Stage 3 `glibc`/`systemd`/`attr`/`acl`/`perl`/`tar` audited & retested in final chroot + live QEMU (details in `m1-test-audit.md`) |
| **Minimal M2 Package Pipeline** (`m2_builder.py`, `packages/core/gzip/`, `build/scripts/build-package.sh`) | **Implemented & Tested (`gzip 1.14` MVP)** | Separated `fetch-package-sources` (`2/2 PASS`), offline `unshare --net` + read-only target rootfs sandbox, `SOURCE_DATE_EPOCH`, normalized `(0:0)` staging, cache key `5343151c...` hit, two clean builds bit-for-bit identical (`31/31`, SHA-256 `d90df66d4cad82777f9248d4c262381bd977180be7373283535a77aae3bea99a`), and verified fail-closed risk checks (`risk-checks.json`). Multi-package DAG & `.fur` emission deferred to late M2 / M3 |
| **Target Rust `1.93.1` Toolchain & Smoke Verification** (`bootstrap/manifests/rust-sources.lock`, `bootstrap/recipes/rust-toolchain/`, `tests/rust-smoke/`) | **Implemented & Tested (PASS)** | `curl 8.18.0`, `cmake 4.2.3`, and `rustc 1.93.1` + `cargo 1.93.1` built completely offline from pinned `stage0 1.92.0` (`d1546348...` archive, zero host DSO leaks); `tests/rust-smoke/` vendored externally (`Cargo.lock` tracked, `vendor/` external), compiled `--frozen --offline` under `--net`, and executed as `furuser` in live Furrbyte QEMU (`FURRBYTE_RUST_SMOKE_OK os=furrbyte threads=4 sum=10000 crc32=a82763ec`, `rc=0`) |

---

## 3. Stage 3 & Post-M1 Upstream Test Results Summary

Full per-test tables, exact failure logs, `glibc` `480 UNSUPPORTED` / `4 XPASS` categories, and live Furrbyte QEMU retest results are recorded in **[`m1-test-audit.md`](m1-test-audit.md)**. Snapshot by outcome category:

| Outcome Category | Count | Packages & Verified Summary |
| --- | --- | --- |
| **`passed`** | `36` | `35` Stage 3 packages (`autoconf`..`zstd`) plus isolated **`libffi 3.5.2`** (`2460/2460 PASS` with `test-sources.lock` DejaGNU stack) |
| **`pgo-profile-tested`** | `1` | `python 3.14.3` (PGO profile task suite executed cleanly) |
| **`post-m1-audited`** | `2` | **`binutils 2.46.0`** (`binutils 346/0`, `gas 2091/0`, `ld 3258/0`, `libctf 38/0`, `libsframe 168/0`; only `gprofng` `tmpdir/gp-gmon` `No calltree`); **`gcc 15.2.0`** (`g++ 248538/0`, `libatomic 54/0`, `libgomp 5988/0`, `libitm 44/0`; `gcc` `33` fails & `libstdc++` `4` fails documented — C23 `glibc 2.43` header checks & LFS-skipped `cpython` plugin) |
| **`retested-chroot-and-qemu`** | `6` | **`attr 2.5.2`** (`30/30` PASS in QEMU), **`acl 2.3.2`** (`10 PASS, 2 XFAIL` non-root in final chroot + `cp`/`root/*` PASS in QEMU), **`tar 1.35`** (`trusted.*` & `security.capability` PASS in QEMU), **`perl 5.42.0`** (`4/4 Net-Ping` PASS in QEMU; `pod2usage2.t` test 39 Stage 2 `libperl` root cause identified & passes on Stage 3 Perl), **`glibc 2.43`** (`11/14` FAILs pass on clean Stage 3 rerun + `io/tst-lchmod` and `support/tst-support_descriptors` PASS in QEMU; `480 UNSUPPORTED` & `4 XPASS` categorized), **`systemd 259.1`** (`6/7` pass in live QEMU under `LC_ALL=C.UTF-8`; `test-execute` D-Bus `StartTransientUnit` succeeds before `ENOENT` on absent `/usr/lib/systemd/tests/testdata`) |

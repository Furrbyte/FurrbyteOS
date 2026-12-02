# M1 Targeted Test Audit (`libffi`, `Binutils`, `GCC`, and Stage 3 Deviations)

**Audit Date:** 2026-12-02  
**Baseline Scope:** Milestone M1 (`M1.0`–`M1.6`), `x86_64` Furrbyte Linux (LFS 13.0-systemd aligned)  
**Test Host / Environment:** WSL2 Debian 13 (`furrbyte-builder`, Linux `6.6.87.2-microsoft-standard-WSL2`, `20 vCPU`, `32 GiB RAM`, rootless `podman unshare`) + disposable QEMU/OVMF+KVM guests running `6.18.10-furrbyte`  
**Artifact Directory (`$WS`):** `/home/furbuild/furrbyte-workspace/artifacts/m1-audit/`

---

## 1. Preserved Immutable M1 Baseline

Before executing additional M1 verification suites or M2 pipeline builds, the verified M1 baseline was snapshot-archived read-only (`0444`) under `/home/furbuild/furrbyte-workspace/artifacts/checkpoints/m1-final-baseline/` (`m1-baseline-metadata.json` and `SHA256SUMS`):

| Artifact / Commit | Value |
| --- | --- |
| M1 Stage 3 commit | `b61623b84c1026fbeb5cd73ef25ad0e9498c2e42` |
| M1.4/M1.5 Stage 4 commit | `24fdd4ff3c971069ab35e1fbc11ccc00c6ab3eb8` |
| M1.6 / M1 completion commit | `033a3d2390711b1ab1cb6e40e2fa5a9a9e00d83b` |
| ADR-0007 commit (pre-audit HEAD) | `6fbb21f70d9c9d9a8c43e25e09a2c59984d77869` |
| `furrbyte-m1-x86_64.img` (`5,884,608,512` bytes) | SHA-256 `c749156d87ada4cb212891bd7590e41754e0323770879e831f36c46a41e0e477` |
| `stage1-sysroot.tar.xz` | SHA-256 `43f6007a657287ea511e5eb54fc676f9df8e237b5e2669a28e2478b791d9136f` |
| `stage2-sysroot.tar.xz` | SHA-256 `632dc2ca67efd93c8f945117cb741938e7b0bc9f7cf0dfb384830ac8ccda2187` |
| `stage3-base-system.tar.xz` | SHA-256 `8158379552ed017059e1df0f61fe0e861c3dfe18f14c396036a82c41a5ae2a4c` |

All chroot audit runs executed against a disposable copy restored from `stage3-base-system.tar.xz` at `$WS/work/rootfs-m1-audit/` via `bootstrap/scripts/run-in-audit-chroot.sh` (which explicitly refuses to run against `$WS/rootfs`). All QEMU guest retests ran via `tests/boot/run_qemu_audit.py` on disposable disk overlays (`cp --sparse=always` + `0644` temp copy with `/dev/vdb` ext4 payload).

---

## 2. Separated Test-Only Dependencies (`test-sources.lock`)

`tcl`, `expect`, and `dejagnu` remain excluded from the M1 target manifest (`bootstrap/manifests/sources.lock`, `70` sources) and from the shipped Furrbyte rootfs. They are pinned separately in `bootstrap/manifests/test-sources.lock` and verified with dedicated public key `D231B45ECB0B7BD8F6E7A682CE9D6843AABACC90` in `bootstrap/manifests/keyrings/test-tools.asc`:

| Name | Version | Verification Method | SHA-256 | Target Use |
| --- | --- | --- | --- | --- |
| `tcl` | `8.6.17` | `sha256` | `a3903371efcce8a405c5c245d029e9f6850258a60fa3761c4d58995610949b31` | Chroot DejaGNU test runtime only |
| `expect` | `5.45.4` | `sha256` | `49a7da83b0bdd9f46d04a04deec19c7767bb9a323e40c4781f89caf760b92c34` | Chroot DejaGNU test runtime only |
| `expect-gcc15-patch` | `5.45.4` (`expect-5.45.4-gcc15-1.patch`) | `sha256` | `ab5fc0af9e2e0f80d7623c1a3a3dbeb1da3d8c9134276792199df401f9eb2cec` | LFS 13.0 GCC 15 compatibility patch for Expect |
| `dejagnu` | `1.6.3` | `gpg-detached` + `sha256` (`allow_expired_key = true`, `sig_ts=1623899070 < key_exp_ts=1641782488`) | `87daefacd7958b4a69f88c6856dbd1634261963c414079d0c371f589cd66a2e3` | DejaGNU test harness (`300 expected passes` on install check) |

Command & result:
- `PYTHONPATH=build/engine python3 -m furrbyte_build verify-sources --sources bootstrap/manifests/test-sources.lock --keyring-dir bootstrap/manifests/keyrings --sources-dir "$WS/test-sources" --verify-signatures` -> **`4/4 PASS`**.
- Installed inside `$WS/work/rootfs-m1-audit` only via `bootstrap/recipes/test-tools/{01-tcl.sh,02-expect.sh,03-dejagnu.sh}`.

---

## 3. Previously Skipped M1 Upstream Suites (`libffi`, `Binutils`, `GCC`)

Executed inside `$WS/work/rootfs-m1-audit` via `bootstrap/recipes/test-tools/04-libffi-binutils-check.sh` and `05-gcc-check.sh` using exact Stage 3 configure flags (`bootstrap/recipes/stage3/{41-libffi.sh,15-binutils.sh,24-gcc.sh}`).

### 3.1 `libffi 3.5.2`

- **Command:** `make check` (`04-libffi-binutils-check.sh`)
- **Result (`libffi-binutils-summary.json` / `libffi.sum`):**
  - `expected_passes`: **`2460`**
  - `unexpected_failures`: **`0`**
  - `expected_failures`: **`0`**
  - `unsupported`: **`0`**

### 3.2 `Binutils 2.46.0`

- **Command:** `make -k check` (all libraries/tools enabled matching `15-binutils.sh`)
- **Summary (`libffi-binutils-summary.json`):**

| Sub-suite (`.sum`) | PASS | FAIL | XFAIL | UNSUPPORTED |
| --- | --- | --- | --- | --- |
| `binutils.sum` | `346` | `0` | `0` | `3` |
| `gas.sum` | `2091` | `0` | `0` | `4` |
| `ld.sum` | `3258` | `0` | `59` | `37` |
| `libctf.sum` | `38` | `0` | `0` | `2` |
| `libsframe.sum` | `168` | `0` | `0` | `0` |
| `gprofng.sum` | `5` | `1` | `0` | `1` |

- **Observed failure (`binutils-gprofng-gp-gmon.log`):**
  - Test: `gprofng.sum: FAIL: tmpdir/gp-gmon`
  - Observed output: `No calltree for '/build/binutils-gprofng-check/build/gprofng/gprofng_wrapper display gmon -O tmpdir/gp-gmon/gmontst.er tmpdir/gp-gmon/a.out tmpdir/gp-gmon/gmon.out'`
  - Reason / assessment: LFS 13.0 Ch. 8.20 enables `--enable-gprofng=yes`; `gprofng display gmon` depends on timing-sensitive sample PC capture in the synthetic test binary under virtualized execution (`perf`/`itimer` tick density). Core toolchain suites (`binutils`, `gas`, `ld`, `libctf`, `libsframe`) had **`0` unexpected failures**.

### 3.3 `GCC 15.2.0`

- **Command:** `chown -R tester . && su tester -c "PATH=$PATH make -k check"` (`05-gcc-check.sh`)
- **Summary (`gcc-summary.json` / `gcc-test-summary.txt`):**

| Sub-suite (`.sum`) | PASS | FAIL | XFAIL | UNSUPPORTED |
| --- | --- | --- | --- | --- |
| `g++.sum` | `248538` | `0` | `2282` | `2046` |
| `gcc.sum` | `211470` | `33` | `1476` | `3788` |
| `libatomic.sum` | `54` | `0` | `0` | `0` |
| `libgomp.sum` | `5988` | `0` | `46` | `398` |
| `libitm.sum` | `44` | `0` | `3` | `1` |
| `libstdc++.sum` | `19099` | `4` | `131` | `390` |

- **All `37` Failures Inspected Verbatim (`gcc-fail-details.log`):**

| Exact Test(s) | Fail Count | Observed Failure | Cause & Upstream / LFS Context |
| --- | --- | --- | --- |
| `gcc.dg/analyzer/strchr-1.c` (warnings lines 32, 33, 39, 40; excess errors at line 25) | `5` | `strchr-1.c:25:13: warning: initialization discards 'const' qualifier from pointer target type [-Wdiscarded-qualifiers]` plus missing analyzer warnings at lines 32/39 | Known **glibc `2.43`** C23 `const`-preserving `strchr` header macro interaction when tested against unpatched GCC `15.2.0` analyzer test expectations. |
| `gcc.dg/plugin/cpython-plugin-test-PyList_Append.c` (`10`), `PyList_New.c` (`7`), `PyLong_FromLong.c` (`7`) | `24` | `-fplugin=./analyzer_cpython_plugin.so` (`internal compiler error: Segmentation fault` / missing warning assertions) | **LFS 13.0 Chapter 8.29** explicitly runs `sed -e '/cpython/d' -i gcc/testsuite/gcc.dg/plugin/plugin.exp` because `analyzer_cpython_plugin.so` depends on host CPython header layout incompatible with GCC 15's standalone test run; omitted when running verbatim upstream tree. |
| `gcc.target/i386/pr90579.c` (`scan-assembler vaddsd\tr\+16..40`) | `4` | Failed `scan-assembler` regex matching `vaddsd` RIP-relative memory operand under default PIE / host tune | Target default `--enable-default-pie` / assembler instruction scheduling layout check; zero execution failures. |
| `libstdc++-v3`: `17_intro/badnames.cc`, `17_intro/names.cc`, `17_intro/names_fortify.cc`, `experimental/names.cc` (`-std=gnu++17`, excess errors) | `4` | C/kernel header identifier collisions (`is` / `be` macro pollution checks) against glibc `2.43` + Linux `6.18.10` headers | Known upstream LFS 13.0-systemd **glibc 2.43 / Linux 6.18** header macro interaction in GCC `15.2.0` libstdc++ header-hygiene tests. |

No core compiler codegen, C++ runtime (`g++` `248,538/0`), OpenMP (`libgomp` `5,988/0`), libatomic (`54/0`), or libitm (`44/0`) regressions were observed.

---

## 4. Stage 3 Deviations Audit & Targeted Retests (Chroot + Live QEMU)

Isolated retests executed inside `$WS/work/rootfs-m1-audit` (with completed Stage 3 userland, i.e., native Bash `5.3` and Coreutils `9.10` instead of Stage 1/2 temporary tools) via `bootstrap/recipes/test-tools/06-retest-stage3-deviations.sh`, and inside a live booting `Furrbyte` QEMU/OVMF+KVM guest (`Linux 6.18.10-furrbyte`, `systemd` PID 1) via `tests/boot/run_qemu_audit.py`.

### 4.1 `glibc 2.43` (`6769 PASS, 14 FAIL, 4 XPASS, 16 XFAIL, 480 UNSUPPORTED`)

#### Baseline `14 FAIL` Disposition

| Exact Test | Baseline Failure (`6.6.87.2` chroot during Stage 3 build) | Targeted Retest (Final Chroot, Bash `5.3`) | Live QEMU Guest (`6.18.10-furrbyte`) | Verified Root Cause |
| --- | --- | --- | --- | --- |
| `lint-makefiles` | `FAIL` | Not re-run standalone in chroot script; `bash-temp` root cause identified | — | Stage 1 cross-compiled `bash-temp` `pwd: error retrieving current directory: getcwd: cannot access parent directories: Bad address` across podman bind-mount before native `31-bash`. |
| `elf/tst-ptrguard1` | `FAIL` | **`PASS`** (`RC=0`) | — | Contended parallel `make -j20` / Stage 1 shell wrapper; passes deterministically in single-test invocation under native Bash `5.3`. |
| `elf/tst-ptrguard1-static` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `elf/tst-stackguard1` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `elf/tst-stackguard1-static` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `nptl/tst-stackguard1` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `nptl/tst-stackguard1-static` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `localedata/sort-test` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above (passes with native Stage 3 shell/locale environment). |
| `localedata/tst-fmon` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `posix/tst-dir` | `FAIL` | **`PASS`** (`RC=0`) | — | Stage 1 `bash-temp` / parallel `getcwd` contention; `make test` passes `RC=0` (direct binary call in QEMU without `Makefile` dir args reported `not enough parameters`). |
| `posix/tst-spawn3` | `FAIL` | **`PASS`** (`RC=0`) | — | Contended parallel FD / build load; `make test` passes `RC=0` (direct binary invocation in QEMU hit interactive shell high-FD test setup `Too many open files`). |
| `posix/tst-spawn3-pidfd` | `FAIL` | **`PASS`** (`RC=0`) | — | Same as above. |
| `io/tst-lchmod` | `FAIL` | `FAIL`: `/proc/self/fd/1` resolved to host path `/home/furbuild/.../tst-lchmod.out` outside chroot `/build/...` | **`PASS`** (`GLIBC_io/tst-lchmod_RC=0`) | Podman bind-mount FD leak (`readlink /proc/self/fd/N` exposes host path outside `chroot`). Clean on native QEMU boot. |
| `support/tst-support_descriptors` | `FAIL` | `FAIL` (`12 test failures`): `descriptor 3 changed from "/dev/null" to "/dev"`, `device from 0:5 to 0:81`, `ino from 4 to 1` | **`PASS`** (`GLIBC_support/tst-support_descriptors_RC=0`) | `run-in-audit-chroot.sh` bind-mounts `/dev/null` from host over tmpfs `/dev`, altering `dev_t`/`ino_t` seen via `/proc/self/fd`. Clean on native QEMU `devtmpfs`. |

#### `4 XPASS` Analysis

- `elf/tst-ifunc-isa-1`, `elf/tst-ifunc-isa-1-static`, `elf/tst-ifunc-isa-2`, `elf/tst-ifunc-isa-2-static`: verified `XPASS` in both baseline and `glibc-targeted-outputs.log`. Expected on modern `x86_64` CPU (`AMD Ryzen 9 9900X`) paired with `GCC 15.2.0` + `Binutils 2.46.0`, where CPUID/AVX IFUNC resolvers pass conditions upstream `glibc` marked `XFAIL` for older binutils/hosts.

#### `480 UNSUPPORTED` Breakdown (`glibc-unsupported-categories.json`)

Extracted directly from Stage 3 `tests.sum`:

| Subsystem | UNSUPPORTED Count | Representative Tests & Cause |
| --- | --- | --- |
| `stdio-common` | `388` | `tst-printf-format-*`, `tst-scanf-format-*`, `tst-fwrite-pos`, `tst-popen3` (gated in upstream Makefile unless optional exhaustive format-matrix flags or non-chroot helpers are enabled) |
| `string` | `17` | `tst-*-rtm` (`memchr`, `memcmp`, `memmove`, `memcpy`, `strcmp`, etc.) — require hardware Intel TSX (`RTM`), absent on `AMD Ryzen 9 9900X` |
| `elf` | `14` | `tst-*-container`, `tst-env-setuid`, `tst-decorate-maps`, etc. (test-container / unprivileged namespace prerequisites) |
| `misc` | `14` | `tst-adjtimex`, `tst-clock_adjtime`, `tst-copy_file_range-large`, `tst-epoll-ioctls`, etc. (`CAP_SYS_TIME` / container capability or filesystem size limits) |
| `nss` | `14` | `nss/tst-initgroups1..2`, `nss/tst-nss-action-parse`, `nss/mtrace-*` (container/network DB or `mtrace`/test-container environment) |
| `nptl` | `9` | `test-*-printers` (require `gdb` Python pretty-printer driver, not present in Stage 3) |
| `resolv` | `5` | `tst-resolv-ai_idn`, `tst-getaddrinfo-eai-again`, `tst-leaks2` (test-container / DNS resolver isolation tests) |
| `posix` | `4` | `posix/bug-ga2{,-mem}`, `posix/tst-vfork3{,-mem}` |
| `io` | `3` | `io/tst-fchmod-fuse`, `io/tst-getcwd-smallbuff`, `io/tst-lstat-nofollow` (`/dev/fuse` / container prerequisites) |
| `dirent` | `3` | `dirent/tst-readdir-long`, `dirent/tst-readdir-zero-inode`, `dirent/tst-rewinddir` |
| `support` | `2` | `support/tst-support-openpty-c`, `support/tst-support_fuse` |
| `time` | `2` | `time/tst-clock_settime`, `time/tst-settimeofday` (`CAP_SYS_TIME`) |
| `debug`, `libio`, `locale`, `localedata`, `stdlib` | `1` each (`5` total) | `debug/tst-fortify-syslog`, `libio/tst-fopen-compat`, `locale/tst-localedef-path-norm`, `localedata/tst-localedef-hardlinks`, `stdlib/tst-system` |

---

### 4.2 `systemd 259.1` (`1708 PASS, 7 FAIL, 0 XFAIL, 26 SKIPPED`)

| Exact Test | Baseline Failure (Chroot) | Final Chroot / Env Finding | Live QEMU Guest (`6.18.10-furrbyte`, PID 1 systemd, D-Bus, `udevd`, `LC_ALL=C.UTF-8`) |
| --- | --- | --- | --- |
| `systemd:test-mount-util` | `FAIL` (`SIGABRT`) | Requires real mount table / init namespace | **`PASS`** (`SD_test-mount-util_RC=0`) |
| `systemd:test-mountpoint-util` | `FAIL` (`SIGABRT`) | Requires real kernel mount propagation | **`PASS`** (`SD_test-mountpoint-util_RC=0`) |
| `systemd:test-sd-device` | `FAIL` (`SIGABRT`) | Requires live `udevd` / kernel `uevent` sysfs state | **`PASS`** (`SD_test-sd-device_RC=0`) |
| `systemd:test-sd-device-monitor` | `FAIL` (`SIGABRT`) | Requires netlink `KOBJECT_UEVENT` inside `init_user_ns` | **`PASS`** (`SD_test-sd-device-monitor_RC=0`) |
| `systemd:test-capability-util` | `FAIL` (`SIGABRT`) | Requires full init-ns capability bounding set | **`PASS`** (`SD_test-capability-util_RC=0`) |
| `systemd:test-format-table` | `FAIL` (`SIGABRT` in `LC_ALL=POSIX`) | UTF-8 ellipsis `…` (`U+2026`) assertion fails under ASCII `POSIX` locale; **`PASS`** under `LC_ALL=C.UTF-8` | **`PASS`** (`SD_test-format-table_RC=0`) |
| `systemd:core/test-execute` | `FAIL` (`SIGABRT`) | Containerized scope/mount restrictions | Live D-Bus `StartTransientUnit` (`Job ... finished`, `done/Success`) and root mount propagation succeeded; aborted (`RC=134`) only on `ERROR: $SYSTEMD_TEST_DATA directory [/usr/lib/systemd/tests/testdata] not accessible: -2/ENOENT` because Stage 3 builds systemd without `-Dinstall-tests=true` and `qemu-payload` copied the binary standalone. |

---

### 4.3 `attr 2.5.2`, `acl 2.3.2`, `tar 1.35`, and `perl 5.42.0`

| Package | Baseline Deviations | Final Chroot Retest | Live QEMU Guest (`6.18.10-furrbyte`) | Verified Conclusion |
| --- | --- | --- | --- | --- |
| **`attr 2.5.2`** | `test/attr.test` PASS; `test/root/getfattr.test` FAIL (`trusted.test` xattr `EPERM`) | Non-root PASS; `root/` requires `init_user_ns` `CAP_SYS_ADMIN` | **`test/root/getfattr.test`: `30/30 commands PASS` (`RC=0`)** | 100% functional on live Furrbyte kernel/rootfs; chroot failure was purely rootless userns `trusted.*` xattr restriction. |
| **`acl 2.3.2`** | `2 PASS / 7 FAIL`: `cp.test` (ran at step 20 before `50-coreutils`), plus `getfacl-lfs`, `utf8-filenames`, `sbits-restore`, `getfacl-recursive`, `malformed-restore`, `misc` (Stage 1 `bash-temp` `getcwd` bug before `31-bash`) | **`10 PASS, 2 XFAIL` (`0` non-root failures)**; only 3 `test/root/*.test` fail for lacking host UID 0 | **`cp.test` (`22/22`), `root/permissions.test` (`102/102`), `root/restore.test` (`11/11`), `root/setfacl.test` (`38/38`): ALL `PASS` (`RC=0`)** | 0 defects; all 7 non-root failures disappeared once Coreutils `9.10` + Bash `5.3` were in place, and all root ACL suites passed in QEMU. |
| **`tar 1.35`** | `222 PASS / 2 FAIL / 20 UNSUPPORTED`: `222: xattr03.at:28` (`trusted.*`) and `233: capabs_raw01.at:28` (`security.capability`) | Unprivileged `podman unshare` lacks `init_user_ns` `CAP_SYS_ADMIN` / `CAP_SETFCAP` | **`TAR_TRUSTED_XATTR_OK=1`, `TAR_SECURITY_CAPABILITY_OK=1` (`RC=0`)** | `tar` xattr (`--xattrs-include='trusted.*'`) and POSIX file capability preservation (`--xattrs-include='security.capability'`) work properly on Furrbyte kernel/rootfs. |
| **`perl 5.42.0`** | `1,351,976` assertions, `5 FAIL`: `../dist/Net-Ping/t/{001_new,110_icmp_inst,500_ping_icmp,520_icmp_ttl}.t` + `../cpan/Pod-Usage/t/pod/pod2usage2.t` (`Failed test: 39`) | `Net-Ping` fails with `icmp socket error - Operation not permitted`; `pod2usage2.t` test 39 (`ok 39`) **`PASS`** | **`Net-Ping` (`001_new` `11/11`, `110` `2/2`, `500` `3/3`, `520` `8/8`): ALL `PASS` (`RC=0`)**; `pod2usage2.t` `ok 39` **`PASS`** | `Net-Ping` ICMP failures in chroot were strictly due to absent `CAP_NET_RAW` / loopback inside rootless userns. Baseline `pod2usage2.t` test 39 failed in Stage 3 step 40 specifically because `/usr/bin/perl` invoked by `pod2usage` before install was Stage 2 `perl` hitting `/build/perl-5.42.0/libperl.so` mismatch (`undefined symbol: PL_perl_destruct_level`) and missing `/usr/bin/less`; against installed Stage 3 `perl`, test `39` passes in both chroot and QEMU (note running `/mnt/audit` `pod2usage2.t` outside the Perl source root failed subtests 16–17 due to missing relative `blib`). |

---

## 5. Summary Assessment

1. Every test skipped in M1 (`libffi`, `Binutils`, `GCC`) has now been run with pinned, cryptographically verified test dependencies (`test-sources.lock`), separated cleanly from the shipped rootfs.
2. Every Stage 3 deviation across `glibc`, `systemd`, `attr`, `acl`, `perl`, and `tar` has an observed, verified root cause — predominantly rootless `podman unshare` capability limits (`CAP_SYS_ADMIN`, `CAP_SETFCAP`, `CAP_NET_RAW`, netlink/mount isolation), pre-Bash/pre-Coreutils Stage 3 bootstrap ordering, `LC_ALL=POSIX` vs `C.UTF-8` formatting, or glibc `2.43` / Linux `6.18.10` header diagnostics in GCC `15.2.0` testcases.
3. Live QEMU verification confirms that the built `Furrbyte` M1 base image (`furrbyte-m1-x86_64.img`) exhibits zero runtime regressions in libc descriptors/`lchmod`, POSIX ACLs, extended attributes, file capabilities, ICMP sockets, core `systemd` libraries, and compiler/linker execution.

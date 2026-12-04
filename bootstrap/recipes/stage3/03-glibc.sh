#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.5: Glibc-2.43
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/glibc-2.43"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/glibc-2.43.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    patch -Np1 -i "${SOURCES_DIR}/glibc-fhs-1.patch"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    echo "rootsbindir=/usr/sbin" > configparms
    ../configure \
      --prefix=/usr \
      --disable-werror \
      --disable-nscd \
      libc_cv_slibdir=/usr/lib \
      --enable-bind-now \
      --enable-stack-protector=strong \
      --enable-kernel=5.4
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    set +e
    make -j"${JOBS}" -k check > "${STEP_BUILD_DIR}/upstream-test.log" 2>&1
    CHECK_RC=$?
    set -e
    if [ ! -f "${SRC}/build/tests.sum" ]; then
      echo "ERROR: glibc tests.sum missing after make check (rc=${CHECK_RC})" >&2
      tail -n 60 "${STEP_BUILD_DIR}/upstream-test.log" >&2 || true
      exit 1
    fi
    cp -f "${SRC}/build/tests.sum" "${STEP_BUILD_DIR}/glibc-tests.sum"
    TESTS_SUM="${SRC}/build/tests.sum" CHECK_RC="${CHECK_RC}" python3 - << 'PY'
import json
import os
from pathlib import Path

# Explicit allowlist of documented rootless-userns/chroot-only glibc test failures.
# Security-critical tests (e.g. elf/tst-stackguard1*, elf/tst-ptrguard1*, nptl/tst-stackguard1*)
# are intentionally NOT allowlisted so any regression fails the build (Issue #18).
EXPECTED_CHROOT_FAILURES = {
    "lint-makefiles",
    "io/tst-lchmod",
    "support/tst-support_descriptors",
    "localedata/sort-test",
    "localedata/tst-fmon",
    "posix/tst-dir",
    "posix/tst-spawn3",
    "posix/tst-spawn3-pidfd",
}

lines = Path(os.environ["TESTS_SUM"]).read_text(encoding="utf-8", errors="replace").splitlines()
counts = {"PASS": 0, "FAIL": 0, "XPASS": 0, "XFAIL": 0, "UNSUPPORTED": 0, "ERROR": 0}
failures: list[str] = []
failed_names: list[str] = []
for line in lines:
    for key in counts:
        if line.startswith(f"{key}: "):
            counts[key] += 1
            if key in ("FAIL", "ERROR"):
                stripped = line.strip()
                failures.append(stripped)
                failed_names.append(stripped.split(": ", 1)[1].strip())
            break
unexpected = sorted(name for name in failed_names if name not in EXPECTED_CHROOT_FAILURES)
total_bad = counts["FAIL"] + counts["ERROR"]
if total_bad == 0:
    status = "passed"
elif not unexpected:
    status = "known-chroot-deviations"
else:
    status = "unexpected-failures"

summary = {
    "package": "glibc",
    "status": status,
    "command": "make -j<JOBS> -k check",
    "check_exit_code": int(os.environ["CHECK_RC"]),
    "passed": counts["PASS"],
    "failed": counts["FAIL"],
    "xpass": counts["XPASS"],
    "xfail": counts["XFAIL"],
    "unsupported": counts["UNSUPPORTED"],
    "errors": counts["ERROR"],
    "failed_tests": failures,
    "expected_chroot_xfail": sorted(EXPECTED_CHROOT_FAILURES),
    "unexpected_failures": unexpected,
    "notes": "Fail-closed against explicit chroot XFAIL allowlist; unexpected regressions fail the build.",
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
if counts["PASS"] < 3500:
    raise SystemExit(f"Anomalously low glibc PASS count: {counts}")
if unexpected:
    raise SystemExit(f"Unexpected glibc test failure(s) not in XFAIL allowlist: {unexpected}")
PY
    ;;
  install)
    cd "${SRC}/build"
    touch /etc/ld.so.conf
    sed '/test-installation/s@$(PERL)@echo not running@' -i ../Makefile
    rm -f /usr/sbin/nscd
    make DESTDIR="${PWD}/dest" install
    install -vm755 dest/usr/lib/*.so.* /usr/lib
    GCC_LIB_DIR="$(dirname "$(gcc -print-libgcc-file-name)")"
    [ -e "${GCC_LIB_DIR}/include/limits.h" ]    || mv -v "${GCC_LIB_DIR}/include-fixed/limits.h" "${GCC_LIB_DIR}/include/limits.h"
    [ -e "${GCC_LIB_DIR}/include/syslimits.h" ] || mv -v "${GCC_LIB_DIR}/include-fixed/syslimits.h" "${GCC_LIB_DIR}/include/syslimits.h"
    rm -rfv "${GCC_LIB_DIR}/include-fixed/"*
    make install
    sed '/RTLDLIST=/s@/usr@@g' -i /usr/bin/ldd
    mkdir -pv /usr/lib/locale
    make -j"${JOBS}" localedata/install-locales

    cat > /etc/nsswitch.conf << "EOF"
# Begin /etc/nsswitch.conf
passwd: files systemd
group: files systemd
shadow: files systemd

hosts: mymachines resolve [!UNAVAIL=return] files myhostname dns
networks: files

protocols: files
services: files
ethers: files
rpc: files
# End /etc/nsswitch.conf
EOF

    cat > /etc/ld.so.conf << "EOF"
# Begin /etc/ld.so.conf
/usr/local/lib
/opt/lib
include /etc/ld.so.conf.d/*.conf
EOF
    mkdir -pv /etc/ld.so.conf.d
    /usr/sbin/ldconfig
    ;;
  post)
    require_nonempty_file /usr/lib/libc.so.6
    require_executable /usr/bin/localedef
    require_nonempty_file /etc/nsswitch.conf
    require_nonempty_file /etc/ld.so.conf
    ;;
esac

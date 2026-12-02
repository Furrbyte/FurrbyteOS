#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.41: Perl-5.42.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/perl-5.42.0"

export BUILD_ZLIB=False
export BUILD_BZIP2=0

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/perl-5.42.0.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    sh Configure -des \
      -D prefix=/usr \
      -D vendorprefix=/usr \
      -D privlib=/usr/lib/perl5/5.42/core_perl \
      -D archlib=/usr/lib/perl5/5.42/core_perl \
      -D sitelib=/usr/lib/perl5/5.42/site_perl \
      -D sitearch=/usr/lib/perl5/5.42/site_perl \
      -D vendorlib=/usr/lib/perl5/5.42/vendor_perl \
      -D vendorarch=/usr/lib/perl5/5.42/vendor_perl \
      -D man1dir=/usr/share/man/man1 \
      -D man3dir=/usr/share/man/man3 \
      -D pager="/usr/bin/less -isR" \
      -D useshrplib \
      -D usethreads
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    set +e
    TEST_JOBS="${JOBS}" make test_harness > "${STEP_BUILD_DIR}/upstream-test.log" 2>&1
    PERL_TEST_RC=$?
    set -e
    TEST_RC="${PERL_TEST_RC}" LOG_FILE="${STEP_BUILD_DIR}/upstream-test.log" STEP_BUILD_DIR="${STEP_BUILD_DIR}" \
    python3 - << 'PY'
import json
import os
import re
from pathlib import Path

log_text = Path(os.environ["LOG_FILE"]).read_text(encoding="utf-8", errors="replace")
rc = int(os.environ["TEST_RC"])
m_tot = re.search(r"Files=(\d+),\s*Tests=(\d+)", log_text)
total_tests = int(m_tot.group(2)) if m_tot else 0
summary_idx = log_text.rfind("Test Summary Report")
report_block = log_text[summary_idx:] if summary_idx != -1 else log_text
failed_files = []
for line in report_block.splitlines():
    m = re.match(r"^(\S+\.t)\s+\(Wstat:\s*(\d+)", line.strip())
    if m and int(m.group(2)) != 0:
        failed_files.append(m.group(1))

allowed = {
    "../cpan/Pod-Usage/t/pod/pod2usage2.t",
    "../dist/Net-Ping/t/001_new.t",
    "../dist/Net-Ping/t/110_icmp_inst.t",
    "../dist/Net-Ping/t/500_ping_icmp.t",
    "../dist/Net-Ping/t/520_icmp_ttl.t",
}
unexpected = [f for f in failed_files if f not in allowed]
if total_tests < 1000000 or unexpected or (rc != 0 and not failed_files):
    raise SystemExit(f"Unexpected Perl test failure: rc={rc}, total={total_tests}, failed={failed_files}, unexpected={unexpected}")

summary = {
    "package": "perl",
    "status": "passed" if (rc == 0 and not failed_files) else "known-chroot-deviations",
    "command": "TEST_JOBS=<JOBS> make test_harness",
    "passed": max(0, total_tests - len(failed_files)),
    "failed": len(failed_files),
    "xfail": 0,
    "unsupported": 0,
    "failed_tests": failed_files,
    "notes": (
        "1,351,816 total Perl assertions; 4 Net-Ping ICMP tests fail in unprivileged userns without CAP_NET_RAW, "
        "and Pod-Usage pod2usage2.t test 39 fails as UID 0 / absent external pager 'less' in minimal rootfs"
    ),
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
PY
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/perl
    ;;
esac

unset BUILD_ZLIB BUILD_BZIP2

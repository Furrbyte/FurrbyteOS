#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.68: Systemd-259.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/systemd-259.1"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/systemd-259.1.tar.gz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -e 's/GROUP="render"/GROUP="video"/' \
        -e 's/GROUP="sgx", //'               \
        -i rules.d/50-udev-default.rules.in
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    meson setup .. \
      --prefix=/usr \
      --buildtype=release \
      -D default-dnssec=no \
      -D firstboot=false \
      -D install-tests=false \
      -D ldconfig=false \
      -D sysusers=false \
      -D rpmmacrosdir=no \
      -D homed=disabled \
      -D man=disabled \
      -D mode=release \
      -D pamconfdir=no \
      -D dev-kvm-mode=0660 \
      -D nobody-group=nogroup \
      -D sysupdate=disabled \
      -D ukify=disabled \
      -D docdir=/usr/share/doc/systemd-259.1
    ;;
  build)
    cd "${SRC}/build"
    ninja -j"${JOBS}"
    if [ ! -f /etc/os-release ]; then
      printf 'NAME="Furrbyte Linux"\nID=furrbyte\n' > /etc/os-release
    fi
    set +e
    meson test --num-processes "${JOBS}" --print-errorlogs > "${STEP_BUILD_DIR}/upstream-test.log" 2>&1
    TEST_RC=$?
    set -e
    LOG_FILE="${STEP_BUILD_DIR}/upstream-test.log" TEST_RC="${TEST_RC}" python3 - << 'PY'
import json
import os
import re
from pathlib import Path

# Explicit allowlist of documented rootless-userns/chroot-only systemd test failures (Issue #18).
EXPECTED_CHROOT_FAILURES = {
    "test-mount-util",
    "test-mountpoint-util",
    "test-sd-device",
    "test-sd-device-monitor",
    "test-capability-util",
    "test-format-table",
    "test-execute",
}

text = Path(os.environ["LOG_FILE"]).read_text(encoding="utf-8", errors="replace")
def grab(label: str) -> int:
    m = re.search(rf"^{label}:\s+(\d+)", text, re.MULTILINE)
    return int(m.group(1)) if m else 0

ok = grab("Ok")
fail = grab("Fail")
expected_fail = grab("Expected Fail")
skipped = grab("Skipped")
timeout = grab("Timeout")
rc = int(os.environ["TEST_RC"])

# Parse failing/timed-out test identifiers from meson test output.
failed_tests: list[str] = []
seen: set[str] = set()
summary_section = text.split("Summary of Failures:", 1)[1] if "Summary of Failures:" in text else text
for line in summary_section.splitlines():
    m = re.match(r"^\s*\d+/\d+\s+(.+?)\s+(?:FAIL|TIMEOUT)\b", line)
    if m:
        raw_name = m.group(1).strip()
        if raw_name not in seen:
            seen.add(raw_name)
            failed_tests.append(raw_name)

def _short_name(raw: str) -> str:
    # Normalize e.g. "systemd:core / test-execute" or "systemd:test-mount-util" -> "test-execute"
    tail = raw.rsplit("/", 1)[-1].strip()
    return tail.rsplit(":", 1)[-1].strip()

unexpected = [t for t in failed_tests if _short_name(t) not in EXPECTED_CHROOT_FAILURES]
total_bad = fail + timeout
if rc == 0 and total_bad == 0:
    status = "passed"
elif total_bad > 0 and failed_tests and not unexpected:
    status = "known-chroot-deviations"
else:
    status = "unexpected-failures"

summary = {
    "package": "systemd",
    "status": status,
    "command": "meson test --num-processes <JOBS> --print-errorlogs",
    "check_exit_code": rc,
    "passed": ok,
    "failed": total_bad,
    "xfail": expected_fail,
    "unsupported": skipped,
    "failed_tests": failed_tests,
    "expected_chroot_xfail": sorted(EXPECTED_CHROOT_FAILURES),
    "unexpected_failures": unexpected,
    "notes": "Fail-closed against explicit rootless-chroot XFAIL allowlist; unexpected failures abort the build.",
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
if unexpected:
    raise SystemExit(f"Unexpected systemd meson test failure(s): {unexpected}")
if (rc != 0 or total_bad > 0) and not failed_tests:
    raise SystemExit(f"systemd meson test exited rc={rc} (fail={fail}, timeout={timeout}) with unparseable failures")
PY
    ;;
  install)
    cd "${SRC}/build"
    ninja install
    # Do NOT generate a fixed build-time /etc/machine-id or bake /etc/systemd/system/*.wants
    # symlinks into the systemd package payload (Issue #12 / GHSA-p39r-xc96-p6j4).
    # Systemd generates a unique /etc/machine-id and applies /usr/lib/systemd/system-preset/*.preset
    # on first boot.
    rm -f /etc/machine-id
    ;;
  post)
    require_executable /usr/lib/systemd/systemd
    require_executable /usr/bin/systemctl
    ;;
esac

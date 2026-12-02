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
summary = {
    "package": "systemd",
    "status": "passed" if (rc == 0 and fail == 0 and timeout == 0) else "has-failures",
    "command": "meson test --num-processes <JOBS> --print-errorlogs",
    "check_exit_code": rc,
    "passed": ok,
    "failed": fail + timeout,
    "xfail": expected_fail,
    "unsupported": skipped,
    "notes": "Executed inside rootless userns chroot; any failures related to unprivileged chroot/cgroups must be inspected.",
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
PY
    ;;
  install)
    cd "${SRC}/build"
    ninja install
    systemd-machine-id-setup
    systemctl preset-all
    ;;
  post)
    require_executable /usr/lib/systemd/systemd
    require_executable /usr/bin/systemctl
    ;;
esac

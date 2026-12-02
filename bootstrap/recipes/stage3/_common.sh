#!/usr/bin/env bash
# Shared helper functions for Stage 3 (base-system, LFS 13.0-systemd Chapter 8).

SCRIPT_DIR_S3="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../stage2/_common.sh
source "${SCRIPT_DIR_S3}/../stage2/_common.sh"

write_upstream_test_summary() {
  local pkg_id="$1"
  local status="$2"
  local command_str="$3"
  local passed="${4:-0}"
  local failed="${5:-0}"
  local xfail="${6:-0}"
  local unsupported="${7:-0}"
  local notes="${8:-}"
  mkdir -p "${STEP_BUILD_DIR}"
  PKG_ID="$pkg_id" STATUS="$status" CMD_STR="$command_str" \
  T_PASS="$passed" T_FAIL="$failed" T_XFAIL="$xfail" T_UNSUP="$unsupported" NOTES="$notes" \
  python3 - << 'PY'
import json
import os
from pathlib import Path

summary = {
    "package": os.environ["PKG_ID"],
    "status": os.environ["STATUS"],
    "command": os.environ["CMD_STR"],
    "passed": int(os.environ["T_PASS"]),
    "failed": int(os.environ["T_FAIL"]),
    "xfail": int(os.environ["T_XFAIL"]),
    "unsupported": int(os.environ["T_UNSUP"]),
    "notes": os.environ["NOTES"],
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
PY
}

run_upstream_check() {
  local pkg_id="$1"
  shift
  local log_file="${STEP_BUILD_DIR}/upstream-test.log"
  local cmd_str="$*"
  set +e
  "$@" > "$log_file" 2>&1
  local rc=$?
  set -e
  if [ "$rc" -eq 0 ]; then
    write_upstream_test_summary "$pkg_id" "passed" "$cmd_str" 1 0 0 0 "Upstream test command exited 0"
  else
    write_upstream_test_summary "$pkg_id" "failed" "$cmd_str" 0 1 0 0 "Upstream test command exited $rc"
    tail -n 60 "$log_file" >&2 || true
    return "$rc"
  fi
}

run_upstream_check_allowlisted() {
  local pkg_id="$1"
  local allow_regex="$2"
  local explanation="$3"
  shift 3
  local log_file="${STEP_BUILD_DIR}/upstream-test.log"
  local cmd_str="$*"
  set +e
  "$@" > "$log_file" 2>&1
  local rc=$?
  set -e
  if [ "$rc" -eq 0 ]; then
    write_upstream_test_summary "$pkg_id" "passed" "$cmd_str" 1 0 0 0 "Upstream test command exited 0"
    return 0
  fi
  PKG_ID="$pkg_id" ALLOW_RE="$allow_regex" EXPLAIN="$explanation" CMD_STR="$cmd_str" \
  LOG_FILE="$log_file" STEP_BUILD_DIR="$STEP_BUILD_DIR" \
  python3 - << 'PY'
import json
import os
import re
from pathlib import Path

log_text = Path(os.environ["LOG_FILE"]).read_text(encoding="utf-8", errors="replace")
# Include automake test-suite.log if present in cwd
ts_log = Path("test-suite.log")
extra = ts_log.read_text(encoding="utf-8", errors="replace") if ts_log.is_file() else ""
if extra:
    Path(os.environ["LOG_FILE"]).write_text(log_text + "\n=== test-suite.log ===\n" + extra, encoding="utf-8")

fails = [line.strip() for line in log_text.splitlines() if re.match(r"^FAIL:\s+\S+", line.strip())]
passes = [line.strip() for line in log_text.splitlines() if re.match(r"^PASS:\s+\S+", line.strip())]
allow_re = re.compile(os.environ["ALLOW_RE"])
unexpected = [f for f in fails if not allow_re.search(f)]
if not fails or unexpected:
    print(f"Unexpected failures in {os.environ['PKG_ID']}: fails={fails}, unexpected={unexpected}", flush=True)
    raise SystemExit(1)

summary = {
    "package": os.environ["PKG_ID"],
    "status": "known-chroot-deviations",
    "command": os.environ["CMD_STR"],
    "passed": len(passes),
    "failed": len(fails),
    "xfail": 0,
    "unsupported": 0,
    "failed_tests": fails,
    "notes": os.environ["EXPLAIN"],
}
Path(os.environ["STEP_BUILD_DIR"], "upstream-test-summary.json").write_text(
    json.dumps(summary, indent=2) + "\n", encoding="utf-8"
)
PY
}

pip_build_and_install() {
  local src_dir="$1"
  local dist_name="$2"
  case "$PHASE" in
    extract)
      reset_chroot_build_dir
      tar -xf "${SOURCES_DIR}/${ARCHIVE_NAME}" -C "${STEP_BUILD_DIR}"
      test -d "$src_dir"
      ;;
    configure)
      test -x /usr/bin/pip3
      ;;
    build)
      cd "$src_dir"
      pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps "$PWD"
      ;;
    install)
      cd "$src_dir"
      pip3 install --no-index --find-links dist --no-cache-dir --no-deps --no-user "$dist_name"
      ;;
    post)
      :
      ;;
  esac
}

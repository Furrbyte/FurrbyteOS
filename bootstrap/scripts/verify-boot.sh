#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"

select_python() {
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
      if "$cand" -c "import sys; assert sys.version_info >= (3, 11)" >/dev/null 2>&1; then
        printf '%s\n' "$cand"
        return 0
      fi
    fi
  done
  echo "ERROR: Python >= 3.11 is required to run M1.6 boot verification." >&2
  return 1
}

PYTHON_BIN="$(select_python)"
exec "$PYTHON_BIN" "${REPO_ROOT}/tests/boot/verify_qemu_boot.py" "$@"

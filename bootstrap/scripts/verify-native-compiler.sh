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
  echo "ERROR: Python >= 3.11 is required to run furrbyte_build." >&2
  return 1
}

PYTHON_BIN="$(select_python)"
export PYTHONPATH="${REPO_ROOT}/build/engine${PYTHONPATH:+:${PYTHONPATH}}"

exec "$PYTHON_BIN" -m furrbyte_build verify-native-compiler "$@"

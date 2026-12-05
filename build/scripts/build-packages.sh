#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
export PYTHONPATH="$repo/build/engine${PYTHONPATH:+:$PYTHONPATH}"
exec podman unshare unshare --mount --propagation private python3 -m furrbyte_build.batch "$@"

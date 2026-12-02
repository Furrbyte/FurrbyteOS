#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.48: Flit-Core-3.12.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

ARCHIVE_NAME="flit_core-3.12.0.tar.gz"
pip_build_and_install "${STEP_BUILD_DIR}/flit_core-3.12.0" flit_core
if [ "$PHASE" = "post" ]; then
  python3 -c "import flit_core"
fi

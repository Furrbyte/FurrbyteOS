#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.50: Wheel-0.46.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

ARCHIVE_NAME="wheel-0.46.3.tar.gz"
pip_build_and_install "${STEP_BUILD_DIR}/wheel-0.46.3" wheel
if [ "$PHASE" = "post" ]; then
  python3 -c "import wheel"
fi

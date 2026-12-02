#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.49: Packaging-26.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

ARCHIVE_NAME="packaging-26.0.tar.gz"
pip_build_and_install "${STEP_BUILD_DIR}/packaging-26.0" packaging
if [ "$PHASE" = "post" ]; then
  python3 -c "import packaging"
fi

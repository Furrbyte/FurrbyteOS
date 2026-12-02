#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.66: MarkupSafe-3.0.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

ARCHIVE_NAME="markupsafe-3.0.3.tar.gz"
pip_build_and_install "${STEP_BUILD_DIR}/markupsafe-3.0.3" MarkupSafe
if [ "$PHASE" = "post" ]; then
  python3 -c "import markupsafe"
fi

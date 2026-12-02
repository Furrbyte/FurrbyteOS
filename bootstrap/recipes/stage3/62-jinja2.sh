#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.67: Jinja2-3.1.6
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

ARCHIVE_NAME="jinja2-3.1.6.tar.gz"
pip_build_and_install "${STEP_BUILD_DIR}/jinja2-3.1.6" Jinja2
if [ "$PHASE" = "post" ]; then
  python3 -c "import jinja2"
fi

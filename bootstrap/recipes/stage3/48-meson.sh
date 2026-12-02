#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.53: Meson-1.10.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/meson-1.10.1"
ARCHIVE_NAME="meson-1.10.1.tar.gz"

case "$PHASE" in
  install)
    cd "$SRC"
    pip3 install --no-index --find-links dist --no-cache-dir --no-deps --no-user meson
    install -vDm644 data/shell-completions/bash/meson /usr/share/bash-completion/completions/meson
    install -vDm644 data/shell-completions/zsh/_meson /usr/share/zsh/site-functions/_meson
    ;;
  post)
    require_executable /usr/bin/meson
    python3 -c "import mesonbuild"
    ;;
  *)
    pip_build_and_install "$SRC" meson
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.35: Grep-3.12
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/grep-3.12"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/grep-3.12.tar.xz" -C "${STEP_BUILD_DIR}"
    sed -i "s/echo/#echo/" "${SRC}/src/egrep.sh"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check grep make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/grep
    ;;
esac

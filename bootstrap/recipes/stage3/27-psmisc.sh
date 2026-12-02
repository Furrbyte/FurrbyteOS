#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.32: Psmisc-23.7
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/psmisc-23.7"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/psmisc-23.7.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check psmisc make check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/fuser
    require_executable /usr/bin/killall
    ;;
esac

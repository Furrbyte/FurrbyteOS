#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.43: Automake-1.18.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/automake-1.18.1"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/automake-1.18.1.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --docdir=/usr/share/doc/automake-1.18.1
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check automake make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/automake
    ;;
esac

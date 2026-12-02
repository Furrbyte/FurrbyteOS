#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.14: Bc-7.0.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/bc-7.0.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/bc-7.0.3.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    CC='gcc -std=c99' ./configure --prefix=/usr -G -O3 -r
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check bc make test
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/bc
    ;;
esac

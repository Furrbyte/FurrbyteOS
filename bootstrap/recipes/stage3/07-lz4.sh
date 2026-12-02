#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.9: Lz4-1.10.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/lz4-1.10.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/lz4-1.10.0.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" BUILD_STATIC=no PREFIX=/usr
    run_upstream_check lz4 make -j1 BUILD_STATIC=no PREFIX=/usr check
    ;;
  install)
    cd "$SRC"
    make BUILD_STATIC=no PREFIX=/usr install
    ;;
  post)
    require_executable /usr/bin/lz4
    require_nonempty_file /usr/lib/liblz4.so.1
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.6: Zlib-1.3.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/zlib-1.3.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/zlib-1.3.2.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check zlib make check
    ;;
  install)
    cd "$SRC"
    make install
    rm -fv /usr/lib/libz.a
    ;;
  post)
    require_nonempty_file /usr/lib/libz.so.1
    test ! -e /usr/lib/libz.a
    ;;
esac

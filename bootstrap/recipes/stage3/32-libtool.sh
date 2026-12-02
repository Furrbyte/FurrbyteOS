#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.37: Libtool-2.5.4
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/libtool-2.5.4"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/libtool-2.5.4.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check libtool make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    rm -fv /usr/lib/libltdl.a
    ;;
  post)
    require_executable /usr/bin/libtool
    require_nonempty_file /usr/lib/libltdl.so
    ;;
esac

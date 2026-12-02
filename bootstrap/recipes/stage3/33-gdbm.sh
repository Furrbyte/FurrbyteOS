#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.38: GDBM-1.26
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gdbm-1.26"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gdbm-1.26.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --enable-libgdbm-compat
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check gdbm make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_nonempty_file /usr/lib/libgdbm.so
    ;;
esac

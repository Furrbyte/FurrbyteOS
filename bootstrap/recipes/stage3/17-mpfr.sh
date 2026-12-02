#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.21: MPFR-4.2.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/mpfr-4.2.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/mpfr-4.2.2.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --enable-thread-safe --docdir=/usr/share/doc/mpfr-4.2.2
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    make html
    run_upstream_check mpfr make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    make install-html
    ;;
  post)
    require_nonempty_file /usr/lib/libmpfr.so.6
    ;;
esac

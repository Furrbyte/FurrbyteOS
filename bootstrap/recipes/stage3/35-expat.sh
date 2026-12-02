#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.40: Expat-2.7.4
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/expat-2.7.4"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/expat-2.7.4.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/expat-2.7.4
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check expat make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    install -v -m644 doc/*.{html,css} /usr/share/doc/expat-2.7.4
    ;;
  post)
    require_nonempty_file /usr/lib/libexpat.so.1
    ;;
esac

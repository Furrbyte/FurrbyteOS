#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.12: Readline-8.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/readline-8.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/readline-8.3.tar.gz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i '/MV.*old/d' Makefile.in
    sed -i '/{OLDSUFF}/c:' support/shlib-install
    sed -i 's/-Wl,-rpath,[^ ]*//' support/shobj-conf
    sed -e '270a\     else\n       chars_avail = 1;' -e '288i\   result = -1;' -i.orig input.c
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --with-curses --docdir=/usr/share/doc/readline-8.3
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" SHLIB_LIBS="-lncursesw"
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_nonempty_file /usr/lib/libreadline.so.8
    ;;
esac

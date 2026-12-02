#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.45: Libelf from Elfutils-0.194
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/elfutils-0.194"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/elfutils-0.194.tar.bz2" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --disable-debuginfod \
      --enable-libdebuginfod=dummy
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" -C lib
    make -j"${JOBS}" -C libelf
    ;;
  install)
    cd "$SRC"
    make -C libelf install
    install -vm644 config/libelf.pc /usr/lib/pkgconfig
    rm -fv /usr/lib/libelf.a
    ;;
  post)
    require_nonempty_file /usr/lib/libelf.so.1
    test ! -e /usr/lib/libelf.a
    ;;
esac

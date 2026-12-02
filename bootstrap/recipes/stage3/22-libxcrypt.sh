#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.26: Libxcrypt-4.5.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/libxcrypt-4.5.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/libxcrypt-4.5.2.tar.xz" -C "${STEP_BUILD_DIR}"
    sed -i '/strchr/s/const//' "${SRC}"/lib/crypt-{sm3,gost}-yescrypt.c
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --enable-hashes=strong,glibc \
      --enable-obsolete-api=no \
      --disable-static \
      --disable-failure-tokens
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check libxcrypt make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    make distclean
    ./configure \
      --prefix=/usr \
      --enable-hashes=strong,glibc \
      --enable-obsolete-api=glibc \
      --disable-static \
      --disable-failure-tokens
    make -j"${JOBS}"
    cp -av --remove-destination .libs/libcrypt.so.1* /usr/lib
    ;;
  post)
    require_nonempty_file /usr/lib/libcrypt.so.2
    require_nonempty_file /usr/lib/libcrypt.so.1
    ;;
esac

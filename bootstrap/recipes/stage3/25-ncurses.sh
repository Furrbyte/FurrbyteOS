#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.30: Ncurses-6.6
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/ncurses-6.6"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/ncurses-6.6.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --mandir=/usr/share/man \
      --with-shared \
      --without-debug \
      --without-normal \
      --with-cxx-shared \
      --enable-pc-files \
      --with-pkg-config-libdir=/usr/lib/pkgconfig
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make DESTDIR="${PWD}/dest" install
    sed -e 's/^#if.*XOPEN.*$/#if 1/' -i dest/usr/include/curses.h
    cp --remove-destination -av dest/* /
    for lib in ncurses form panel menu; do
      ln -sfv "lib${lib}w.so" "/usr/lib/lib${lib}.so"
      ln -sfv "${lib}w.pc" "/usr/lib/pkgconfig/${lib}.pc"
    done
    ln -sfv libncursesw.so /usr/lib/libcurses.so
    mkdir -p /usr/share/doc
    cp -v -R doc -T /usr/share/doc/ncurses-6.6

    make distclean
    ./configure \
      --prefix=/usr \
      --with-shared \
      --without-normal \
      --without-debug \
      --without-cxx-binding \
      --with-abi-version=5
    make -j"${JOBS}" sources libs
    cp -av lib/lib*.so.5* /usr/lib
    ;;
  post)
    require_nonempty_file /usr/lib/libncursesw.so.6
    test -e /usr/lib/libncurses.so
    ;;
esac

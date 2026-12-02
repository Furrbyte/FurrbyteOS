#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.3: Ncurses-6.6
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/ncurses-6.6"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/ncurses-6.6.tar.gz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    mkdir -p build
    pushd build >/dev/null
      ../configure --prefix="${LFS}/tools" AWK=gawk
      make -j"${JOBS}" -C include
      make -j"${JOBS}" -C progs tic
      assert_under_workspace "${LFS}/tools/bin"
      install -m 0755 progs/tic "${LFS}/tools/bin/tic"
    popd >/dev/null

    ./configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(./config.guess)" \
      --mandir=/usr/share/man \
      --with-manpage-format=normal \
      --with-shared \
      --without-normal \
      --with-cxx-shared \
      --without-debug \
      --without-ada \
      --disable-stripping \
      AWK=gawk
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    ln -sfv libncursesw.so "${LFS}/usr/lib/libncurses.so"
    sed -e 's/^#if.*XOPEN.*$/#if 1/' -i "${LFS}/usr/include/curses.h"
    ;;
  post)
    require_executable "${LFS}/tools/bin/tic"
    require_nonempty_file "${LFS}/usr/lib/libncursesw.so.6"
    test -L "${LFS}/usr/lib/libncurses.so"
    require_nonempty_file "${LFS}/usr/include/curses.h"
    grep -q '^#if 1$' "${LFS}/usr/include/curses.h"
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.7: Bzip2-1.0.8
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/bzip2-1.0.8"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/bzip2-1.0.8.tar.gz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i 's@\(ln -s -f \)$(PREFIX)/bin/@\1@' Makefile
    sed -i 's@(PREFIX)/man@(PREFIX)/share/man@g' Makefile
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" -f Makefile-libbz2_so
    make clean
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make PREFIX=/usr install
    cp -av libbz2.so.* /usr/lib
    ln -sfv libbz2.so.1.0.8 /usr/lib/libbz2.so
    ln -sfv libbz2.so.1.0.8 /usr/lib/libbz2.so.1
    cp -v bzip2-shared /usr/bin/bzip2
    for i in /usr/bin/{bzcat,bunzip2}; do
      ln -sfv bzip2 "$i"
    done
    rm -fv /usr/lib/libbz2.a
    ;;
  post)
    require_executable /usr/bin/bzip2
    require_nonempty_file /usr/lib/libbz2.so.1.0.8
    test ! -e /usr/lib/libbz2.a
    ;;
esac

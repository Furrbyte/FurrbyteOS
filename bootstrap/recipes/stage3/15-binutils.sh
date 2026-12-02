#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.19: Binutils-2.46.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/binutils-2.46.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/binutils-2.46.0.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --prefix=/usr \
      --sysconfdir=/etc \
      --enable-ld=default \
      --enable-plugins \
      --enable-shared \
      --disable-werror \
      --enable-64-bit-bfd \
      --enable-new-dtags \
      --with-system-zlib \
      --enable-default-hash-style=gnu
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}" tooldir=/usr
    write_upstream_test_summary binutils skipped-missing-dejagnu "make -k check" 0 0 0 0 \
      "dejagnu/expect/tcl are not in M1 70-source lock; native linker/assembler verified in post and verify-native-compiler"
    ;;
  install)
    cd "${SRC}/build"
    make tooldir=/usr install
    rm -rfv /usr/lib/lib{bfd,ctf,ctf-nobfd,gprofng,opcodes,sframe}.a /usr/share/doc/gprofng/
    ;;
  post)
    require_executable /usr/bin/ld
    require_executable /usr/bin/as
    require_executable /usr/bin/readelf
    ;;
esac

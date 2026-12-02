#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.16: Xz-5.8.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/xz-5.8.2"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/xz-5.8.2.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(build-aux/config.guess)" \
      --disable-static \
      --docdir=/usr/share/doc/xz-5.8.2
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    rm -v "${LFS}/usr/lib/liblzma.la"
    ;;
  post)
    require_executable "${LFS}/usr/bin/xz"
    require_nonempty_file "${LFS}/usr/lib/liblzma.so.5"
    test ! -e "${LFS}/usr/lib/liblzma.la"
    ;;
esac

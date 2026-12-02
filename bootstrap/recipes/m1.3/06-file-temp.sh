#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.7: File-5.46
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/file-5.46"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/file-5.46.tar.gz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    mkdir -p build
    pushd build >/dev/null
      ../configure \
        --disable-bzlib \
        --disable-libseccomp \
        --disable-xzlib \
        --disable-zlib
      make -j"${JOBS}"
    popd >/dev/null

    ./configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(./config.guess)"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" FILE_COMPILE="$(pwd)/build/src/file"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    rm -v "${LFS}/usr/lib/libmagic.la"
    ;;
  post)
    require_executable "${LFS}/usr/bin/file"
    require_nonempty_file "${LFS}/usr/lib/libmagic.so.1"
    test ! -e "${LFS}/usr/lib/libmagic.la"
    ;;
esac

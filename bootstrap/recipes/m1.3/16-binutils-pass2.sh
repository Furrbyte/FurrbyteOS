#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.17: Binutils-2.46.0 - Pass 2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/binutils-2.46.0"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/binutils-2.46.0.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed '6031s/$add_dir//' -i.orig ltmain.sh
    ! cmp -s ltmain.sh.orig ltmain.sh
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --prefix=/usr \
      --build="$(../config.guess)" \
      --host="${LFS_TGT}" \
      --disable-nls \
      --enable-shared \
      --enable-gprofng=no \
      --disable-werror \
      --enable-64-bit-bfd \
      --enable-new-dtags \
      --enable-default-hash-style=gnu
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "${SRC}/build"
    make DESTDIR="${LFS}" install
    rm -v "${LFS}"/usr/lib/lib{bfd,ctf,ctf-nobfd,opcodes,sframe}.{a,la}
    ;;
  post)
    require_executable "${LFS}/usr/bin/ld"
    require_executable "${LFS}/usr/bin/as"
    for stem in bfd ctf ctf-nobfd opcodes sframe; do
      for ext in a la; do
        test ! -e "${LFS}/usr/lib/lib${stem}.${ext}"
      done
    done
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 5.3: GCC-15.2.0 - Pass 1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/gcc-15.2.0"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/gcc-15.2.0.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    tar -xf "${SOURCES_DIR}/mpfr-4.2.2.tar.xz"
    mv -v mpfr-4.2.2 mpfr
    tar -xf "${SOURCES_DIR}/gmp-6.3.0.tar.xz"
    mv -v gmp-6.3.0 gmp
    tar -xf "${SOURCES_DIR}/mpc-1.3.1.tar.gz"
    mv -v mpc-1.3.1 mpc

    case "$(uname -m)" in
      x86_64)
        sed -e '/m64=/s/lib64/lib/' -i.orig gcc/config/i386/t-linux64
        grep -q 'm64=\.\./lib' gcc/config/i386/t-linux64
        ! grep -q 'm64=.*lib64' gcc/config/i386/t-linux64
        ;;
      *)
        echo "ERROR: Unsupported architecture $(uname -m)" >&2
        exit 2
        ;;
    esac
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --target="${LFS_TGT}" \
      --prefix="${LFS}/tools" \
      --with-glibc-version=2.43 \
      --with-sysroot="${LFS}" \
      --with-newlib \
      --without-headers \
      --enable-default-pie \
      --enable-default-ssp \
      --disable-nls \
      --disable-shared \
      --disable-multilib \
      --disable-threads \
      --disable-libatomic \
      --disable-libgomp \
      --disable-libquadmath \
      --disable-libssp \
      --disable-libvtv \
      --disable-libstdcxx \
      --enable-languages=c,c++
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}/tools"
    cd "${SRC}/build"
    make install
    ;;
  post)
    cd "$SRC"
    GCC_BIN="${LFS}/tools/bin/${LFS_TGT}-gcc"
    require_executable "$GCC_BIN"
    LIBGCC_PATH="$("$GCC_BIN" -print-libgcc-file-name)"
    LIMITS_H="$(dirname "$LIBGCC_PATH")/include/limits.h"
    assert_under_workspace "$LIMITS_H"
    cat gcc/limitx.h gcc/glimits.h gcc/limity.h > "$LIMITS_H"
    require_nonempty_file "$LIMITS_H"
    grep -q 'include_next <limits.h>' "$LIMITS_H"
    echo "Generated full limits.h at: $LIMITS_H"
    ;;
esac

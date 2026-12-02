#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.18: GCC-15.2.0 - Pass 2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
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

    sed '/thread_header =/s/@.*@/gthr-posix.h/' \
      -i libgcc/Makefile.in libstdc++-v3/include/Makefile.in
    grep -q 'gthr-posix.h' libgcc/Makefile.in
    grep -q 'gthr-posix.h' libstdc++-v3/include/Makefile.in
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --build="$(../config.guess)" \
      --host="${LFS_TGT}" \
      --target="${LFS_TGT}" \
      --prefix=/usr \
      --with-build-sysroot="${LFS}" \
      --enable-default-pie \
      --enable-default-ssp \
      --disable-nls \
      --disable-multilib \
      --disable-libatomic \
      --disable-libgomp \
      --disable-libquadmath \
      --disable-libsanitizer \
      --disable-libssp \
      --disable-libvtv \
      --enable-languages=c,c++ \
      LDFLAGS_FOR_TARGET="-L$PWD/${LFS_TGT}/libgcc"
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "${SRC}/build"
    make DESTDIR="${LFS}" install
    rm -vf "${LFS}"/usr/lib/lib{stdc++{,exp,fs},supc++}.la
    ln -sfv gcc "${LFS}/usr/bin/cc"
    ;;
  post)
    require_executable "${LFS}/usr/bin/gcc"
    require_executable "${LFS}/usr/bin/g++"
    test -L "${LFS}/usr/bin/cc"
    test "$(readlink "${LFS}/usr/bin/cc")" = "gcc"
    require_nonempty_file "${LFS}/usr/lib/libgcc_s.so.1"
    require_nonempty_file "${LFS}/usr/lib/libstdc++.so.6"
    for la in libstdc++.la libstdc++exp.la libstdc++fs.la libsupc++.la; do
      test ! -e "${LFS}/usr/lib/${la}"
    done
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 5.5: Glibc-2.43 (with glibc-fhs-1.patch)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/glibc-2.43"

case "$PHASE" in
  extract)
    reset_step_build_dir
    case "$(uname -m)" in
      x86_64)
        mkdir -p "${LFS}/lib64"
        ln -sfv ../lib/ld-linux-x86-64.so.2 "${LFS}/lib64/ld-linux-x86-64.so.2"
        ln -sfv ../lib/ld-linux-x86-64.so.2 "${LFS}/lib64/ld-lsb-x86-64.so.3"
        ;;
      *)
        echo "ERROR: Unsupported architecture $(uname -m)" >&2
        exit 2
        ;;
    esac
    tar -xf "${SOURCES_DIR}/glibc-2.43.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    patch -Np1 -i "${SOURCES_DIR}/glibc-fhs-1.patch"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    echo "rootsbindir=/usr/sbin" > configparms
    ../configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(../scripts/config.guess)" \
      --disable-nscd \
      libc_cv_slibdir=/usr/lib \
      --enable-kernel=5.4
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "${SRC}/build"
    make DESTDIR="${LFS}" install
    sed '/RTLDLIST=/s@/usr@@g' -i "${LFS}/usr/bin/ldd"
    ;;
  post)
    require_nonempty_file "${LFS}/usr/lib/libc.so.6"
    require_nonempty_file "${LFS}/usr/lib/ld-linux-x86-64.so.2"
    require_nonempty_file "${LFS}/usr/lib/Scrt1.o"
    require_nonempty_file "${LFS}/usr/lib/crti.o"
    require_nonempty_file "${LFS}/usr/lib/crtn.o"
    test -L "${LFS}/lib64/ld-linux-x86-64.so.2"

    SANITY_DIR="${STEP_BUILD_DIR}/sanity"
    mkdir -p "$SANITY_DIR"
    cd "$SANITY_DIR"
    echo 'int main(){return 0;}' | "${LFS}/tools/bin/${LFS_TGT}-gcc" -x c - -v -Wl,--verbose -o a.out > dummy.log 2>&1
    "${LFS}/tools/bin/${LFS_TGT}-readelf" -l a.out > readelf.txt
    grep -q '\[Requesting program interpreter: /lib64/ld-linux-x86-64.so.2\]' readelf.txt
    grep -E "${LFS}/.*crt[1in]\.o succeeded" dummy.log
    grep -F "attempt to open ${LFS}/usr/lib/libc.so.6 succeeded" dummy.log
    grep -F "found ld-linux-x86-64.so.2 at ${LFS}/usr/lib/ld-linux-x86-64.so.2" dummy.log
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.29: GCC-15.2.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gcc-15.2.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gcc-15.2.0.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i 's/char [*]q/const &/' libgomp/affinity-fmt.c
    case "$(uname -m)" in
      x86_64)
        sed -e '/m64=/s/lib64/lib/' -i.orig gcc/config/i386/t-linux64
        ;;
    esac
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --prefix=/usr \
      LD=ld \
      --enable-languages=c,c++ \
      --enable-default-pie \
      --enable-default-ssp \
      --enable-host-pie \
      --disable-multilib \
      --disable-bootstrap \
      --disable-fixincludes \
      --with-system-zlib
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    write_upstream_test_summary gcc skipped-missing-dejagnu "su tester make -k check" 0 0 0 0 \
      "dejagnu/expect/tcl are not in M1 70-source lock; native C/C++/exceptions/pthread compiler sanity suite executed in post and verify-native-compiler"
    ;;
  install)
    cd "${SRC}/build"
    make install
    chown -v -R root:root /usr/lib/gcc/"$(gcc -dumpmachine)"/15.2.0/include{,-fixed}
    ln -sfvr /usr/bin/cpp /usr/lib
    ln -sfv gcc.1 /usr/share/man/man1/cc.1
    mkdir -pv /usr/lib/bfd-plugins
    ln -sfv "../../libexec/gcc/$(gcc -dumpmachine)/15.2.0/liblto_plugin.so" /usr/lib/bfd-plugins/
    mkdir -pv /usr/share/gdb/auto-load/usr/lib
    mv -v /usr/lib/*gdb.py /usr/share/gdb/auto-load/usr/lib || true
    ;;
  post)
    require_executable /usr/bin/gcc
    require_executable /usr/bin/g++
    cd "${SRC}/build"
    echo 'int main(){}' | cc -x c - -v -Wl,--verbose > dummy.log 2>&1
    readelf_out="$(readelf -l a.out)"
    grep -q ': /lib64/ld-linux-x86-64.so.2' <<<"$readelf_out"
    grep -q -E '/usr/lib.*/S?crt[1in].*succeeded' dummy.log
    grep -q '^ /usr/include' dummy.log
    grep -q 'SEARCH_DIR("/usr/lib")' dummy.log
    grep -q 'attempt to open /usr/lib/libc.so.6 ' dummy.log
    grep -q 'found ld-linux-x86-64.so.2 at /usr/lib/ld-linux-x86-64.so.2' dummy.log
    cat dummy.log > "${STEP_BUILD_DIR}/upstream-test.log"
    rm -f a.out dummy.log
    ;;
esac

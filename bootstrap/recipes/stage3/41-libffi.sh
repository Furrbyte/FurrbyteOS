#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.46: Libffi-3.5.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/libffi-3.5.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/libffi-3.5.2.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --disable-static \
      --with-gcc-arch=x86-64
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    write_upstream_test_summary libffi skipped-missing-dejagnu "make check" 0 0 0 0 \
      "dejagnu/expect/tcl are not in M1 70-source lock"
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_nonempty_file /usr/lib/libffi.so.8
    ;;
esac

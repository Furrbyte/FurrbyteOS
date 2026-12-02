#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.57: Gawk-5.3.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gawk-5.3.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gawk-5.3.2.tar.xz" -C "${STEP_BUILD_DIR}"
    sed -i 's/extras//' "${SRC}/Makefile.in"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    chown -R tester .
    run_upstream_check gawk su tester -c "PATH=$PATH make check"
    chown -R root:root .
    ;;
  install)
    cd "$SRC"
    rm -f /usr/bin/gawk-5.3.2
    make install
    ln -sfv gawk.1 /usr/share/man/man1/awk.1
    mkdir -p /usr/share/doc/gawk-5.3.2
    cp -v doc/awkforai.txt /usr/share/doc/gawk-5.3.2/ || true
    ;;
  post)
    require_executable /usr/bin/gawk
    ;;
esac

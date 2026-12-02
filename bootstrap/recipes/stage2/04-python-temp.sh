#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 7.10: Python-3.14.3 (temporary chroot)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/Python-3.14.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/Python-3.14.3.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --enable-shared \
      --without-ensurepip \
      --without-static-libpython
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/python3
    python3 --version
    ;;
esac

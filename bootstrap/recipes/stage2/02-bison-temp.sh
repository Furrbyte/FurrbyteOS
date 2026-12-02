#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 7.8: Bison-3.8.2 (temporary chroot)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/bison-3.8.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/bison-3.8.2.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --docdir=/usr/share/doc/bison-3.8.2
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
    require_executable /usr/bin/bison
    ;;
esac

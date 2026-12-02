#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.54: Kmod-34.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/kmod-34.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/kmod-34.2.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    meson setup --prefix=/usr .. --buildtype=release -D manpages=false
    ;;
  build)
    cd "${SRC}/build"
    ninja -j"${JOBS}"
    ;;
  install)
    cd "${SRC}/build"
    ninja install
    ;;
  post)
    require_executable /usr/bin/kmod
    require_nonempty_file /usr/lib/libkmod.so
    ;;
esac

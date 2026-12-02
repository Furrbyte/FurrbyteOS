#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.8: Xz-5.8.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/xz-5.8.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/xz-5.8.2.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/xz-5.8.2
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check xz make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/xz
    require_nonempty_file /usr/lib/liblzma.so.5
    ;;
esac

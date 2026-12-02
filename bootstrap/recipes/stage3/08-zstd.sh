#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.10: Zstd-1.5.7
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/zstd-1.5.7"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/zstd-1.5.7.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" prefix=/usr
    run_upstream_check zstd make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make prefix=/usr install
    rm -fv /usr/lib/libzstd.a
    ;;
  post)
    require_executable /usr/bin/zstd
    require_nonempty_file /usr/lib/libzstd.so.1
    test ! -e /usr/lib/libzstd.a
    ;;
esac

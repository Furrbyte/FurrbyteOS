#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.39: Gperf-3.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gperf-3.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gperf-3.3.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --docdir=/usr/share/doc/gperf-3.3
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check gperf make -j1 check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/gperf
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.25: Libcap-2.77
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/libcap-2.77"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/libcap-2.77.tar.xz" -C "${STEP_BUILD_DIR}"
    sed -i '/install -m.*STA/d' "${SRC}/libcap/Makefile"
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" prefix=/usr lib=lib
    run_upstream_check libcap make test
    ;;
  install)
    cd "$SRC"
    make prefix=/usr lib=lib install
    ;;
  post)
    require_nonempty_file /usr/lib/libcap.so.2
    ;;
esac

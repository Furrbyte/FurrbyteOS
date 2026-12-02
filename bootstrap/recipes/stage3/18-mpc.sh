#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.22: MPC-1.3.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/mpc-1.3.1"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/mpc-1.3.1.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/mpc-1.3.1
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    make html
    run_upstream_check mpc make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    make install-html
    ;;
  post)
    require_nonempty_file /usr/lib/libmpc.so.3
    ;;
esac

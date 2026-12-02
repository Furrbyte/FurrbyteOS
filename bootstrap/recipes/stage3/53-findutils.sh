#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.58: Findutils-4.10.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/findutils-4.10.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/findutils-4.10.0.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --localstatedir=/var/lib/locate
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    chown -R tester .
    run_upstream_check findutils su tester -c "PATH=$PATH make -j${JOBS} check"
    chown -R root:root .
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/find
    ;;
esac

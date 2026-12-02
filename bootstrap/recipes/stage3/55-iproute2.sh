#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.60: IPRoute2-6.18.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/iproute2-6.18.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/iproute2-6.18.0.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i /ARPD/d Makefile
    rm -fv man/man8/arpd.8
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" NETNS_RUN_DIR=/run/netns
    ;;
  install)
    cd "$SRC"
    make SBINDIR=/usr/sbin install
    install -vDm644 COPYING README* -t /usr/share/doc/iproute2-6.18.0
    ;;
  post)
    require_executable /usr/sbin/ip
    ;;
esac

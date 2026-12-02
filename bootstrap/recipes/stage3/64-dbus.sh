#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.69: D-Bus-1.16.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/dbus-1.16.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/dbus-1.16.2.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    meson setup --prefix=/usr --buildtype=release --wrap-mode=nofallback ..
    ;;
  build)
    cd "${SRC}/build"
    ninja -j"${JOBS}"
    ;;
  install)
    cd "${SRC}/build"
    ninja install
    mkdir -pv /var/lib/dbus
    ln -sfv /etc/machine-id /var/lib/dbus/machine-id
    ;;
  post)
    require_executable /usr/bin/dbus-daemon
    test -L /var/lib/dbus/machine-id
    ;;
esac

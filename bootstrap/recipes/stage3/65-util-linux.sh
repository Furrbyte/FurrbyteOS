#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.70: Util-linux-2.41.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/util-linux-2.41.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/util-linux-2.41.3.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --bindir=/usr/bin \
      --libdir=/usr/lib \
      --runstatedir=/run \
      --sbindir=/usr/sbin \
      --disable-chfn-chsh \
      --disable-login \
      --disable-nologin \
      --disable-su \
      --disable-setpriv \
      --disable-runuser \
      --disable-pylibmount \
      --disable-liblastlog2 \
      --disable-static \
      --without-python \
      ADJTIME_PATH=/var/lib/hwclock/adjtime \
      --docdir=/usr/share/doc/util-linux-2.41.3
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    mkdir -pv /var/lib/hwclock
    make install
    ;;
  post)
    require_executable /usr/sbin/agetty
    require_executable /usr/bin/mount
    require_executable /usr/bin/lsblk
    ;;
esac

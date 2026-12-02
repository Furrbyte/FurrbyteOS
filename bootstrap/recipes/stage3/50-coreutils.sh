#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.55: Coreutils-9.10
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/coreutils-9.10"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/coreutils-9.10.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    FORCE_UNSAFE_CONFIGURE=1 ./configure \
      --prefix=/usr \
      --enable-no-install-program=kill,uptime
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make install
    mv -v /usr/bin/chroot /usr/sbin
    if [ -f /usr/share/man/man1/chroot.1 ]; then
      mkdir -p /usr/share/man/man8
      mv -v /usr/share/man/man1/chroot.1 /usr/share/man/man8/chroot.8
      sed -i 's/"1"/"8"/' /usr/share/man/man8/chroot.8
    fi
    ;;
  post)
    require_executable /usr/bin/ls
    require_executable /usr/sbin/chroot
    ;;
esac

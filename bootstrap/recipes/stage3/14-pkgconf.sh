#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.18: Pkgconf-2.5.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/pkgconf-2.5.1"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/pkgconf-2.5.1.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/pkgconf-2.5.1
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make install
    ln -sfv pkgconf /usr/bin/pkg-config
    ln -sfv pkgconf.1 /usr/share/man/man1/pkg-config.1
    ;;
  post)
    require_executable /usr/bin/pkgconf
    require_executable /usr/bin/pkg-config
    ;;
esac

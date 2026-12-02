#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.61: Kbd-2.9.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/kbd-2.9.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/kbd-2.9.0.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i '/RESIZECONS_PROGS=/s/yes/no/' configure
    sed -i 's/resizecons.8 //' docs/man/man8/Makefile.in
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-vlock
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check kbd make check
    ;;
  install)
    cd "$SRC"
    make install
    mkdir -p /usr/share/doc/kbd-2.9.0
    cp -R -v docs/doc -T /usr/share/doc/kbd-2.9.0
    ;;
  post)
    require_executable /usr/bin/loadkeys
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.72: Procps-ng-4.0.6
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/procps-ng-4.0.6"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/procps-ng-4.0.6.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --docdir=/usr/share/doc/procps-ng-4.0.6 \
      --disable-static \
      --disable-kill \
      --enable-watch8bit \
      --with-systemd
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    chown -R tester .
    run_upstream_check procps-ng su tester -c "PATH=$PATH make check"
    chown -R root:root .
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/ps
    ;;
esac

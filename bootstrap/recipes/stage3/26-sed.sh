#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.31: Sed-4.9
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/sed-4.9"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/sed-4.9.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    make html
    chown -R tester .
    run_upstream_check sed su tester -c "PATH=$PATH make -j${JOBS} check"
    chown -R root:root .
    ;;
  install)
    cd "$SRC"
    make install
    install -d -m755 /usr/share/doc/sed-4.9
    install -m644 doc/sed.html /usr/share/doc/sed-4.9
    ;;
  post)
    require_executable /usr/bin/sed
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.36: Bash-5.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/bash-5.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/bash-5.3.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --without-bash-malloc --with-installed-readline --docdir=/usr/share/doc/bash-5.3
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    chown -R tester .
    run_upstream_check bash su tester -c "PATH=$PATH LC_ALL=C.UTF-8 make tests" < /dev/null
    chown -R root:root .
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/bash
    ;;
esac

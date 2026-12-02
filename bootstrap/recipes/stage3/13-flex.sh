#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.15: Flex-2.6.4
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/flex-2.6.4"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/flex-2.6.4.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/flex-2.6.4
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check flex make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    ln -sfv flex /usr/bin/lex
    ln -sfv flex.1 /usr/share/man/man1/lex.1
    ;;
  post)
    require_executable /usr/bin/flex
    require_executable /usr/bin/lex
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.12: Make-4.4.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/make-4.4.1"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/make-4.4.1.tar.gz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(build-aux/config.guess)"
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    ;;
  post)
    require_executable "${LFS}/usr/bin/make"
    ;;
esac

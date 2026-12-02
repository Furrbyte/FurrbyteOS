#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.2: M4-1.4.21
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/m4-1.4.21"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/m4-1.4.21.tar.xz" -C "${STEP_BUILD_DIR}"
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
    require_executable "${LFS}/usr/bin/m4"
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.4: Bash-5.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/bash-5.3"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/bash-5.3.tar.gz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --build="$(sh support/config.guess)" \
      --host="${LFS_TGT}" \
      --without-bash-malloc
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    ln -sfv bash "${LFS}/bin/sh"
    ;;
  post)
    require_executable "${LFS}/usr/bin/bash"
    test -L "${LFS}/bin/sh"
    test "$(readlink "${LFS}/bin/sh")" = "bash"
    ;;
esac

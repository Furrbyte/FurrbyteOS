#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 5.4: Linux-6.18.10 API Headers
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/linux-6.18.10"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/linux-6.18.10.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    make mrproper
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" headers
    find usr/include -type f ! -name '*.h' -delete
    ;;
  install)
    assert_under_workspace "${LFS}/usr"
    cd "$SRC"
    mkdir -p "${LFS}/usr"
    cp -rv usr/include "${LFS}/usr"
    ;;
  post)
    require_nonempty_file "${LFS}/usr/include/linux/version.h"
    require_nonempty_file "${LFS}/usr/include/asm/unistd.h"
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 5.2: Binutils-2.46.0 - Pass 1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/binutils-2.46.0"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/binutils-2.46.0.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --prefix="${LFS}/tools" \
      --with-sysroot="${LFS}" \
      --target="${LFS_TGT}" \
      --disable-nls \
      --enable-gprofng=no \
      --disable-werror \
      --enable-new-dtags \
      --enable-default-hash-style=gnu
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}/tools"
    cd "${SRC}/build"
    make install
    ;;
  post)
    for tool in as ld ar ranlib readelf strip; do
      require_executable "${LFS}/tools/bin/${LFS_TGT}-${tool}"
    done
    "${LFS}/tools/bin/${LFS_TGT}-ld" --version | head -n 2
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 5.6: Libstdc++ from GCC-15.2.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/gcc-15.2.0"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/gcc-15.2.0.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "${SRC}/libstdc++-v3"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../libstdc++-v3/configure \
      --host="${LFS_TGT}" \
      --build="$(../config.guess)" \
      --prefix=/usr \
      --disable-multilib \
      --disable-nls \
      --disable-libstdcxx-pch \
      --with-gxx-include-dir="/tools/${LFS_TGT}/include/c++/15.2.0"
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "${SRC}/build"
    make DESTDIR="${LFS}" install
    rm -vf "${LFS}"/usr/lib/lib{stdc++{,exp,fs},supc++}.la
    ;;
  post)
    require_nonempty_file "${LFS}/usr/lib/libstdc++.so.6"
    require_nonempty_file "${LFS}/tools/${LFS_TGT}/include/c++/15.2.0/iostream"
    require_nonempty_file "${LFS}/tools/${LFS_TGT}/include/c++/15.2.0/${LFS_TGT}/bits/c++config.h"
    for la in libstdc++.la libstdc++exp.la libstdc++fs.la libsupc++.la; do
      if [ -e "${LFS}/usr/lib/${la}" ]; then
        echo "ERROR: Forbidden libtool .la file still present: ${LFS}/usr/lib/${la}" >&2
        exit 1
      fi
    done
    ;;
esac

#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.20: GMP-6.3.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gmp-6.3.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gmp-6.3.0.tar.xz" -C "${STEP_BUILD_DIR}"
    sed -i '/long long t1;/,+1s/()/(...)/' "${SRC}/configure"
    ;;
  configure)
    cd "$SRC"
    # Build portable x86-64 baseline with runtime CPU dispatch (Issue #13)
    cp -v configfsf.guess config.guess
    cp -v configfsf.sub config.sub
    ./configure \
      --prefix=/usr \
      --enable-cxx \
      --enable-fat \
      --disable-static \
      --docdir=/usr/share/doc/gmp-6.3.0
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    make html
    run_upstream_check gmp make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    make install-html
    ;;
  post)
    require_nonempty_file /usr/lib/libgmp.so.10
    require_nonempty_file /usr/lib/libgmpxx.so
    ;;
esac

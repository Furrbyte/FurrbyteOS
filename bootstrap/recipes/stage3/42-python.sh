#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.47: Python-3.14.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/Python-3.14.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/Python-3.14.3.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --enable-shared \
      --with-system-expat \
      --enable-optimizations \
      --without-static-libpython
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    write_upstream_test_summary python pgo-profile-tested "make (PGO profile-opt)" 1 0 0 0 \
      "Built with --enable-optimizations (PGO); full regrtest suite omitted to avoid offline network/timeout skips"
    ;;
  install)
    cd "$SRC"
    make install
    cat > /etc/pip.conf << "EOF"
[global]
root-user-action = ignore
disable-pip-version-check = true
EOF
    ;;
  post)
    require_executable /usr/bin/python3
    require_executable /usr/bin/pip3
    python3 -m pip --version
    ;;
esac

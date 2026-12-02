#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.44: OpenSSL-3.6.1
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/openssl-3.6.1"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/openssl-3.6.1.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./config \
      --prefix=/usr \
      --openssldir=/etc/ssl \
      --libdir=lib \
      shared \
      zlib-dynamic
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    HARNESS_JOBS="${JOBS}" run_upstream_check openssl make test
    ;;
  install)
    cd "$SRC"
    sed -i '/INSTALL_LIBS/s/libcrypto.a libssl.a//' Makefile
    make MANSUFFIX=ssl install
    rm -rf /usr/share/doc/openssl-3.6.1
    if [ -d /usr/share/doc/openssl ]; then
      mv -v /usr/share/doc/openssl /usr/share/doc/openssl-3.6.1
    else
      mkdir -pv /usr/share/doc/openssl-3.6.1
    fi
    cp -vfr doc/* /usr/share/doc/openssl-3.6.1
    ;;
  post)
    require_executable /usr/bin/openssl
    require_nonempty_file /usr/lib/libssl.so.3
    ;;
esac

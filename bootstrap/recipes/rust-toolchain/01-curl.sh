#!/usr/bin/env bash
set -euo pipefail

# BLFS 13.0 Chapter 17: cURL-8.18.0 (installed into isolated work/rootfs-m2-rust)
SRC="${AUDIT_BUILD_DIR}/curl-8.18.0"
rm -rf "$SRC"
tar -xf "${RUST_SOURCES_DIR}/curl-8.18.0.tar.xz" -C "${AUDIT_BUILD_DIR}"

cd "$SRC"
./configure \
  --prefix=/usr \
  --disable-static \
  --with-openssl \
  --without-libpsl \
  --enable-threaded-resolver \
  --with-ca-path=/etc/ssl/certs

make -j"${JOBS}"
make install
cd /
rm -rf "$SRC"
curl --version | head -n 2

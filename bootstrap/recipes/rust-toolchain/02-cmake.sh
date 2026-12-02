#!/usr/bin/env bash
set -euo pipefail

# BLFS 13.0 Chapter 13: CMake-4.2.3 (installed into isolated work/rootfs-m2-rust)
SRC="${AUDIT_BUILD_DIR}/cmake-4.2.3"
rm -rf "$SRC"
tar -xf "${RUST_SOURCES_DIR}/cmake-4.2.3.tar.gz" -C "${AUDIT_BUILD_DIR}"

cd "$SRC"
sed -i '/"lib64"/s/64//' Modules/GNUInstallDirs.cmake

./bootstrap \
  --prefix=/usr \
  --system-libs \
  --mandir=/share/man \
  --no-system-jsoncpp \
  --no-system-cppdap \
  --no-system-librhash \
  --no-system-libarchive \
  --no-system-libuv \
  --no-system-nghttp2 \
  --parallel="${JOBS}" \
  --docdir=/share/doc/cmake-4.2.3

make -j"${JOBS}"
make install
cd /
rm -rf "$SRC"
cmake --version

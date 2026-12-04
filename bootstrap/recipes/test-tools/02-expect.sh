#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.7: Expect-5.45.4 (installed only into isolated audit rootfs copy)
pty_out="$(python3 -c 'from pty import spawn; spawn(["echo", "ok"])')"
grep -q 'ok' <<<"$pty_out"

SRC="${AUDIT_BUILD_DIR}/expect5.45.4"
rm -rf "$SRC"
tar -xf "${TEST_SOURCES_DIR}/expect5.45.4.tar.gz" -C "${AUDIT_BUILD_DIR}"

cd "$SRC"
patch -Np1 -i "${TEST_SOURCES_DIR}/expect-5.45.4-gcc15-1.patch"

./configure \
  --prefix=/usr \
  --with-tcl=/usr/lib \
  --enable-shared \
  --disable-rpath \
  --mandir=/usr/share/man \
  --with-tclinclude=/usr/include

make -j"${JOBS}"
make test
make install
ln -svf expect5.45.4/libexpect5.45.4.so /usr/lib
rm -rf "$SRC"
expect -v

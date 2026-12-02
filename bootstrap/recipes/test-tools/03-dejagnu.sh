#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.8: DejaGNU-1.6.3 (installed only into isolated audit rootfs copy)
SRC="${AUDIT_BUILD_DIR}/dejagnu-1.6.3"
rm -rf "$SRC"
tar -xf "${TEST_SOURCES_DIR}/dejagnu-1.6.3.tar.gz" -C "${AUDIT_BUILD_DIR}"

mkdir -pv "${SRC}/build"
cd "${SRC}/build"
../configure --prefix=/usr
makeinfo --html --no-split -o doc/dejagnu.html ../doc/dejagnu.texi
makeinfo --plaintext       -o doc/dejagnu.txt  ../doc/dejagnu.texi

make -j"${JOBS}" check
make install
install -v -dm755 /usr/share/doc/dejagnu-1.6.3
install -v -m644 doc/dejagnu.{html,txt} /usr/share/doc/dejagnu-1.6.3
cd /
rm -rf "$SRC"
runtest --version

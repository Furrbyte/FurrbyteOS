#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.6: Tcl-8.6.17 (installed only into isolated audit rootfs copy)
SRC="${AUDIT_BUILD_DIR}/tcl8.6.17"
rm -rf "$SRC"
tar -xf "${TEST_SOURCES_DIR}/tcl8.6.17-src.tar.gz" -C "${AUDIT_BUILD_DIR}"

SRCDIR="$SRC"
cd "${SRC}/unix"
./configure \
  --prefix=/usr \
  --mandir=/usr/share/man \
  --disable-rpath

make -j"${JOBS}"

sed -e "s|$SRCDIR/unix|/usr/lib|" \
    -e "s|$SRCDIR|/usr/include|" \
    -i tclConfig.sh

sed -e "s|$SRCDIR/unix/pkgs/tdbc1.1.12|/usr/lib/tdbc1.1.12|" \
    -e "s|$SRCDIR/pkgs/tdbc1.1.12/generic|/usr/include|"    \
    -e "s|$SRCDIR/pkgs/tdbc1.1.12/library|/usr/lib/tcl8.6|" \
    -e "s|$SRCDIR/pkgs/tdbc1.1.12|/usr/include|"            \
    -i pkgs/tdbc1.1.12/tdbcConfig.sh 2>/dev/null || true

sed -e "s|$SRCDIR/unix/pkgs/itcl4.3.5|/usr/lib/itcl4.3.5|" \
    -e "s|$SRCDIR/pkgs/itcl4.3.5/generic|/usr/include|"    \
    -e "s|$SRCDIR/pkgs/itcl4.3.5|/usr/include|"            \
    -i pkgs/itcl4.3.5/itclConfig.sh 2>/dev/null || true

make test

make install
chmod -v u+w /usr/lib/libtcl8.6.so
make install-private-headers
ln -sfv tclsh8.6 /usr/bin/tclsh
if [ -f /usr/share/man/man3/Thread.3 ]; then
  mv -v /usr/share/man/man3/{Thread,Tcl_Thread}.3
fi
rm -rf "$SRC"
tcl_ver="$(echo 'puts [info patchlevel]' | tclsh)"
grep -qx '8.6.17' <<<"$tcl_ver"

#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "ERROR: Expected single phase argument (prepare|build|check|install)." >&2
  exit 2
fi
PHASE="$1"

: "${SOURCES_DIR:?SOURCES_DIR must be set}"
: "${BUILD_DIR:?BUILD_DIR must be set}"
: "${DESTDIR:?DESTDIR must be set}"
: "${JOBS:=1}"

SRC="${BUILD_DIR}/bzip2-1.0.8"

case "$PHASE" in
  prepare)
    rm -rf "$SRC"
    tar -xf "${SOURCES_DIR}/bzip2-1.0.8.tar.gz" -C "${BUILD_DIR}"
    cd "$SRC"
    sed -i 's@\(ln -s -f \)$(PREFIX)/bin/@\1@' Makefile
    sed -i 's@(PREFIX)/man@(PREFIX)/share/man@g' Makefile
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" -f Makefile-libbz2_so
    make clean
    make -j"${JOBS}"
    ;;
  check)
    cd "$SRC"
    make test
    ;;
  install)
    cd "$SRC"
    make PREFIX="${DESTDIR}/usr" install
    mkdir -p "${DESTDIR}/usr/lib" "${DESTDIR}/usr/bin"
    cp -a libbz2.so.* "${DESTDIR}/usr/lib/"
    ln -sf libbz2.so.1.0.8 "${DESTDIR}/usr/lib/libbz2.so"
    ln -sf libbz2.so.1.0.8 "${DESTDIR}/usr/lib/libbz2.so.1"
    cp -f bzip2-shared "${DESTDIR}/usr/bin/bzip2"
    for tool in bzcat bunzip2; do
      ln -sf bzip2 "${DESTDIR}/usr/bin/${tool}"
    done
    rm -f "${DESTDIR}/usr/lib/libbz2.a"
    ;;
  *)
    echo "ERROR: Unsupported M2 build phase: ${PHASE}" >&2
    exit 2
    ;;
esac

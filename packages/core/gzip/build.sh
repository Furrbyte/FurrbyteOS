#!/usr/bin/env bash
set -euo pipefail

# Furrbyte M2 Package Recipe Build Script: GNU Gzip 1.14
if [ "$#" -ne 1 ]; then
  echo "ERROR: Expected single phase argument (prepare|build|check|install)." >&2
  exit 2
fi
PHASE="$1"

: "${SOURCES_DIR:?SOURCES_DIR must be set}"
: "${BUILD_DIR:?BUILD_DIR must be set}"
: "${DESTDIR:?DESTDIR must be set}"
: "${JOBS:=1}"

SRC="${BUILD_DIR}/gzip-1.14"

case "$PHASE" in
  prepare)
    rm -rf "$SRC"
    tar -xf "${SOURCES_DIR}/gzip-1.14.tar.xz" -C "${BUILD_DIR}"
    ;;
  build)
    cd "$SRC"
    ./configure --prefix=/usr
    make -j"${JOBS}"
    ;;
  check)
    cd "$SRC"
    make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make DESTDIR="${DESTDIR}" install
    ;;
  *)
    echo "ERROR: Unsupported M2 build phase: ${PHASE}" >&2
    exit 2
    ;;
esac

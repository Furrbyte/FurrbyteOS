#!/usr/bin/env bash
set -euo pipefail

cd "${BUILD_DIR:?}"
case "${1:?Missing build phase}" in
    prepare) tar -xf "${SOURCES_DIR:?}/file-5.46.tar.gz" ;;
    build)
        cd file-5.46
        ./configure --prefix=/usr --disable-static
        make -j"${JOBS:-1}"
        ;;
    check)
        cd file-5.46
        make check
        printf 'Furrbyte Linux\n' > sample.txt
        test "$(src/file -bm magic/magic.mgc --mime-type sample.txt)" = text/plain
        src/file -bm magic/magic.mgc /usr/bin/bash | grep -q '^ELF '
        ;;
    install)
        make -C file-5.46 DESTDIR="${DESTDIR:?}" install
        ;;
    *) exit 2 ;;
esac

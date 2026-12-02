#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.33: Gettext-1.0
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gettext-1.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gettext-1.0.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/gettext-1.0
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check gettext make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    chmod -v 0755 /usr/lib/preloadable_libintl.so
    ;;
  post)
    require_executable /usr/bin/msgfmt
    require_executable /usr/bin/xgettext
    require_nonempty_file /usr/lib/preloadable_libintl.so
    ;;
esac

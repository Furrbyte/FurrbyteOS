#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 7.7: Gettext-1.0 (temporary chroot tools)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/gettext-1.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/gettext-1.0.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure --disable-shared
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    cp -v gettext-tools/src/{msgfmt,msgmerge,xgettext} /usr/bin
    ;;
  post)
    for bin in msgfmt msgmerge xgettext; do
      require_executable "/usr/bin/${bin}"
    done
    ;;
esac

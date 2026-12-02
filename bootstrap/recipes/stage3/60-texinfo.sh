#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.65: Texinfo-7.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/texinfo-7.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/texinfo-7.2.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed 's/! $output_file eq/$output_file ne/' -i tp/Texinfo/Convert/*.pm
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check texinfo make -j"${JOBS}" check
    ;;
  install)
    cd "$SRC"
    make install
    make TEXMF=/usr/share/texmf install-tex
    pushd /usr/share/info >/dev/null
      rm -vf dir
      for f in *; do
        [ -f "$f" ] && install-info "$f" dir 2>/dev/null || true
      done
    popd >/dev/null
    ;;
  post)
    require_executable /usr/bin/makeinfo
    ;;
esac

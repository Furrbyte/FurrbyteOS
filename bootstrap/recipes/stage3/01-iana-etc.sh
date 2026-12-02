#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.3: Iana-Etc-20260202
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/iana-etc-20260202"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/iana-etc-20260202.tar.gz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure|build)
    :
    ;;
  install)
    cd "$SRC"
    cp -v services protocols /etc
    ;;
  post)
    require_nonempty_file /etc/services
    require_nonempty_file /etc/protocols
    ;;
esac

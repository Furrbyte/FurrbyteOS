#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.5 (tzdata2025c, ordered before glibc per m1-build-plan.toml)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/tzdata2025c"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    mkdir -p "$SRC"
    tar -xf "${SOURCES_DIR}/tzdata2025c.tar.gz" -C "$SRC"
    test -f "${SRC}/etcetera"
    ;;
  configure|build)
    test -x /usr/sbin/zic
    ;;
  install)
    cd "$SRC"
    ZONEINFO=/usr/share/zoneinfo
    mkdir -pv "${ZONEINFO}"/{posix,right}
    for tz in etcetera southamerica northamerica europe africa antarctica asia australasia backward; do
      zic -L /dev/null   -d "$ZONEINFO"       "${tz}"
      zic -L /dev/null   -d "${ZONEINFO}/posix" "${tz}"
      zic -L leapseconds -d "${ZONEINFO}/right" "${tz}"
    done
    cp -v zone.tab zone1970.tab iso3166.tab "$ZONEINFO"
    zic -d "$ZONEINFO" -p America/New_York
    ln -sfv /usr/share/zoneinfo/UTC /etc/localtime
    ;;
  post)
    require_nonempty_file /usr/share/zoneinfo/UTC
    test -L /etc/localtime
    ;;
esac

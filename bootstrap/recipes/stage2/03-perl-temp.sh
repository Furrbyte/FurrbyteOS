#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 7.9: Perl-5.42.0 (temporary chroot)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/perl-5.42.0"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/perl-5.42.0.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    sh Configure -des \
      -D prefix=/usr \
      -D vendorprefix=/usr \
      -D useshrplib \
      -D privlib=/usr/lib/perl5/5.42/core_perl \
      -D archlib=/usr/lib/perl5/5.42/core_perl \
      -D sitelib=/usr/lib/perl5/5.42/site_perl \
      -D sitearch=/usr/lib/perl5/5.42/site_perl \
      -D vendorlib=/usr/lib/perl5/5.42/vendor_perl \
      -D vendorarch=/usr/lib/perl5/5.42/vendor_perl
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_executable /usr/bin/perl
    ;;
esac

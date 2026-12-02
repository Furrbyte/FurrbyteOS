#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 6.5: Coreutils-9.10
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
m12_init "$@"

SRC="${STEP_BUILD_DIR}/coreutils-9.10"

case "$PHASE" in
  extract)
    reset_step_build_dir
    tar -xf "${SOURCES_DIR}/coreutils-9.10.tar.xz" -C "${STEP_BUILD_DIR}"
    test -d "$SRC"
    ;;
  configure)
    cd "$SRC"
    ./configure \
      --prefix=/usr \
      --host="${LFS_TGT}" \
      --build="$(build-aux/config.guess)" \
      --enable-install-program=hostname \
      --enable-no-install-program=kill,uptime
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    assert_under_workspace "${LFS}"
    cd "$SRC"
    make DESTDIR="${LFS}" install
    mv -v "${LFS}/usr/bin/chroot" "${LFS}/usr/sbin"
    mkdir -pv "${LFS}/usr/share/man/man8"
    mv -v "${LFS}/usr/share/man/man1/chroot.1" "${LFS}/usr/share/man/man8/chroot.8"
    sed -i 's/"1"/"8"/' "${LFS}/usr/share/man/man8/chroot.8"
    ;;
  post)
    require_executable "${LFS}/usr/bin/ls"
    require_executable "${LFS}/usr/bin/env"
    require_executable "${LFS}/usr/sbin/chroot"
    require_nonempty_file "${LFS}/usr/share/man/man8/chroot.8"
    ;;
esac

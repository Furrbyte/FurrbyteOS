#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.71: E2fsprogs-1.47.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/e2fsprogs-1.47.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/e2fsprogs-1.47.3.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    mkdir -p "${SRC}/build"
    cd "${SRC}/build"
    ../configure \
      --prefix=/usr \
      --sysconfdir=/etc \
      --enable-elf-shlibs \
      --disable-libblkid \
      --disable-libuuid \
      --disable-uuidd \
      --disable-fsck
    ;;
  build)
    cd "${SRC}/build"
    make -j"${JOBS}"
    run_upstream_check e2fsprogs make -j"${JOBS}" check
    ;;
  install)
    cd "${SRC}/build"
    make install
    rm -fv /usr/lib/{libcom_err,libe2p,libext2fs,libss}.a
    if [ -f /usr/share/info/libext2fs.info.gz ]; then
      gunzip -v /usr/share/info/libext2fs.info.gz
      install-info --dir-file=/usr/share/info/dir /usr/share/info/libext2fs.info
    fi
    makeinfo -o doc/com_err.info ../lib/et/com_err.texinfo
    install -v -m644 doc/com_err.info /usr/share/info
    install-info --dir-file=/usr/share/info/dir /usr/share/info/com_err.info
    sed 's/metadata_csum_seed,//' -i /etc/mke2fs.conf
    ;;
  post)
    require_executable /usr/sbin/fsck.ext4
    require_executable /usr/sbin/mkfs.ext4
    ;;
esac

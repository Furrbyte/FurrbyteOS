#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.23: Attr-2.5.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/attr-2.5.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/attr-2.5.2.tar.gz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --sysconfdir=/etc --docdir=/usr/share/doc/attr-2.5.2
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check_allowlisted \
      attr \
      "^FAIL: test/root/getfattr\\.test$" \
      "test/attr.test passed; test/root/getfattr.test fails in rootless userns because setfattr -n trusted.test requires init_user_ns CAP_SYS_ADMIN (Operation not permitted)" \
      make check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_nonempty_file /usr/lib/libattr.so.1
    ;;
esac

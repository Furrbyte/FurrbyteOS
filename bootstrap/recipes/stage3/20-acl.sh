#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.24: Acl-2.3.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/acl-2.3.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/acl-2.3.2.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    ./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/acl-2.3.2
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    run_upstream_check_allowlisted \
      acl \
      "^FAIL: test/(cp|getfacl-lfs|utf8-filenames|sbits-restore|malformed-restore|getfacl-recursive|misc)\\.test$" \
      "test/cp.test expects Stage 3 coreutils rebuilt with libacl (happens at step 50-coreutils); other 6 failures are triggered by Stage 1 cross-compiled bash-temp ..-walk getcwd stderr across /build bind-mount before native 31-bash is built; test/setfacl-X.test and test/getfacl-noacl.test passed" \
      make check
    ;;
  install)
    cd "$SRC"
    make install
    ;;
  post)
    require_nonempty_file /usr/lib/libacl.so.1
    ;;
esac

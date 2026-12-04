#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.27: Shadow-4.19.3
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/shadow-4.19.3"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/shadow-4.19.3.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed -i 's/groups$(EXEEXT) //' src/Makefile.in
    find man -name Makefile.in -exec sed -i 's/groups\.1 / /'   {} \;
    find man -name Makefile.in -exec sed -i 's/getspnam\.3 / /' {} \;
    find man -name Makefile.in -exec sed -i 's/passwd\.5 / /'   {} \;
    sed -e 's:#ENCRYPT_METHOD DES:ENCRYPT_METHOD YESCRYPT:' \
        -e 's:/var/spool/mail:/var/mail:'                   \
        -e '/PATH=/{s@/sbin:@@;s@/bin:@@}'                  \
        -i etc/login.defs
    # Enforce private user home directories (0700) by default (Issue #18)
    if grep -qE '^#?[[:space:]]*HOME_MODE[[:space:]]+' etc/login.defs; then
      sed -i -E 's/^#?[[:space:]]*HOME_MODE[[:space:]]+.*/HOME_MODE\t0700/' etc/login.defs
    else
      printf '\nHOME_MODE\t0700\n' >> etc/login.defs
    fi
    ;;
  configure)
    cd "$SRC"
    touch /usr/bin/passwd
    ./configure \
      --sysconfdir=/etc \
      --disable-static \
      --with-{b,yes}crypt \
      --without-libbsd \
      --disable-logind \
      --with-group-name-max-length=32
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    make exec_prefix=/usr install
    make -C man install-man
    pwconv
    grpconv
    mkdir -p /etc/default
    useradd -D --gid 999
    sed -i '/MAIL/s/yes/no/' /etc/default/useradd
    ;;
  post)
    require_executable /usr/bin/login
    require_executable /usr/bin/passwd
    require_executable /usr/sbin/useradd
    require_nonempty_file /etc/shadow
    require_nonempty_file /etc/gshadow
    grep -qE '^HOME_MODE[[:space:]]+0700$' /etc/login.defs
    ;;
esac

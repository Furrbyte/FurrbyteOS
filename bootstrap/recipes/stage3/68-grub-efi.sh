#!/usr/bin/env bash
set -euo pipefail

# Furrbyte M1 Base System: GRUB 2.14 (x86_64-efi platform)
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/grub-2.14"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/grub-2.14.tar.xz" -C "${STEP_BUILD_DIR}"
    cd "$SRC"
    sed 's/--image-base/--nonexist-linker-option/' -i configure
    echo "depends bli part_gpt" > grub-core/extra_deps.lst
    ;;
  configure)
    cd "$SRC"
    unset CFLAGS CPPFLAGS CXXFLAGS LDFLAGS
    ./configure \
      --prefix=/usr \
      --sysconfdir=/etc \
      --disable-efiemu \
      --with-platform=efi \
      --target=x86_64 \
      --disable-werror
    ;;
  build)
    cd "$SRC"
    unset CFLAGS CPPFLAGS CXXFLAGS LDFLAGS
    make -j"${JOBS}"
    ;;
  install)
    cd "$SRC"
    unset CFLAGS CPPFLAGS CXXFLAGS LDFLAGS
    make install
    if [ -f /etc/bash_completion.d/grub ]; then
      mkdir -p /usr/share/bash-completion/completions
      mv -v /etc/bash_completion.d/grub /usr/share/bash-completion/completions/
    fi
    ;;
  post)
    require_executable /usr/bin/grub-mkstandalone
    test -d /usr/lib/grub/x86_64-efi
    ;;
esac

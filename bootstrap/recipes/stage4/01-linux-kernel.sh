#!/usr/bin/env bash
set -euo pipefail

# Furrbyte M1 Stage 4.1: Linux 6.18.10 x86_64 Kernel inside chroot
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

KVER="6.18.10"
SRC="${STEP_BUILD_DIR}/linux-${KVER}"
FRAG="${STEP_BUILD_DIR}/m1-x86_64.config"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/linux-${KVER}.tar.xz" -C "${STEP_BUILD_DIR}"
    ;;
  configure)
    cd "$SRC"
    if [ ! -f "$FRAG" ]; then
      echo "ERROR: Missing kernel config fragment at $FRAG" >&2
      exit 2
    fi
    make mrproper
    make ARCH=x86_64 defconfig
    ./scripts/kconfig/merge_config.sh -m .config "$FRAG"
    make ARCH=x86_64 olddefconfig
    for opt in CONFIG_EFI_STUB CONFIG_EFI_PARTITION CONFIG_EXT4_FS CONFIG_VFAT_FS \
               CONFIG_VIRTIO_BLK CONFIG_SERIAL_8250_CONSOLE CONFIG_CGROUPS CONFIG_DEVTMPFS; do
      if ! grep -qx "${opt}=y" .config; then
        echo "ERROR: Required kernel config option not enabled (=y): ${opt}" >&2
        exit 1
      fi
    done
    ;;
  build)
    cd "$SRC"
    make -j"${JOBS}" ARCH=x86_64 bzImage modules
    ;;
  install)
    cd "$SRC"
    mkdir -pv /boot
    make ARCH=x86_64 modules_install INSTALL_MOD_PATH=/
    cp -iv arch/x86/boot/bzImage "/boot/vmlinuz-${KVER}-furrbyte"
    cp -iv System.map "/boot/System.map-${KVER}-furrbyte"
    cp -iv .config "/boot/config-${KVER}-furrbyte"
    ;;
  post)
    require_nonempty_file "/boot/vmlinuz-${KVER}-furrbyte"
    require_nonempty_file "/boot/System.map-${KVER}-furrbyte"
    require_nonempty_file "/boot/config-${KVER}-furrbyte"
    ;;
esac

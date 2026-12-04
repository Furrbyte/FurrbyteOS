#!/usr/bin/env bash
set -euo pipefail

# Furrbyte M1 Stage 4.3: Rootless GPT disk image (FAT32 ESP + ext4 rootfs) via podman unshare
if [ "$#" -ne 1 ]; then
  echo "ERROR: Expected phase argument." >&2
  exit 2
fi
PHASE="$1"

: "${FURRBYTE_WORKSPACE:?FURRBYTE_WORKSPACE must be set}"
: "${LFS:?LFS must be set}"
: "${STEP_BUILD_DIR:?STEP_BUILD_DIR must be set}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Mirror shared UUID/label constants without chroot-only checks
FURRBYTE_ESP_PARTUUID="f0000001-0001-4000-a000-000000000001"
FURRBYTE_ROOT_PARTUUID="f0000001-0001-4000-a000-000000000002"
FURRBYTE_DISK_GUID="f0000001-0001-4000-a000-000000000000"
FURRBYTE_ROOT_LABEL="FURRBYTE_ROOT"

IMG_PATH="${FURRBYTE_IMAGE_PATH:-${FURRBYTE_WORKSPACE}/artifacts/m1.5/furrbyte-m1-x86_64.img}"
OUT_DIR="$(dirname -- "$IMG_PATH")"
IMG_NAME="$(basename -- "$IMG_PATH")"
KERNEL_IMAGE="${FURRBYTE_KERNEL_IMAGE:-vmlinuz-6.18.10-furrbyte}"
STAGE_ROOT="${STEP_BUILD_DIR}/rootfs-stage"
ESP_IMG="${STEP_BUILD_DIR}/esp.fat32.img"
ROOT_IMG="${STEP_BUILD_DIR}/root.ext4.img"

ESP_SIZE_MIB=128
ESP_START_SEC=2048
ESP_SECTORS=$((ESP_SIZE_MIB * 2048))
ROOT_START_SEC=$((ESP_START_SEC + ESP_SECTORS))

case "$PHASE" in
  extract)
    for cmd in podman sfdisk mkfs.vfat mmd mcopy mke2fs e2fsck truncate dd sha256sum; do
      if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "ERROR: Required host image tool missing: $cmd" >&2
        exit 1
      fi
    done
    test -f "${LFS}/boot/efi-bootx64.efi"
    test -f "${LFS}/boot/${KERNEL_IMAGE}"
    ;;
  configure)
    podman unshare rm -rf "$STAGE_ROOT" "$ESP_IMG" "$ROOT_IMG"
    mkdir -p "$STEP_BUILD_DIR" "$OUT_DIR"
    ;;
  build)
    # 1. Stage rootfs cleanly using subuid ownership, excluding build/mount dirs
    mkdir -p "$STAGE_ROOT"
    podman unshare tar \
      --numeric-owner --xattrs --acls \
      --exclude='./dev/*' --exclude='./proc/*' --exclude='./sys/*' --exclude='./run/*' \
      --exclude='./sources' --exclude='./sources/*' \
      --exclude='./build' --exclude='./build/*' \
      --exclude='./recipes' --exclude='./recipes/*' \
      --exclude='./tmp/*' --exclude='./tools' --exclude='./tools/*' \
      -cpf - -C "$LFS" . | podman unshare tar --numeric-owner --xattrs --acls -xpf - -C "$STAGE_ROOT"

    # Compute root partition size dynamically (staged size + 1024 MiB headroom, minimum 3072 MiB)
    ROOT_USED_MIB="$(podman unshare du -sm "$STAGE_ROOT" | awk '{print $1}')"
    ROOT_SIZE_MIB=$((ROOT_USED_MIB + 1024))
    if [ "$ROOT_SIZE_MIB" -lt 3072 ]; then
      ROOT_SIZE_MIB=3072
    fi
    # Align to 1 MiB sectors
    ROOT_SECTORS=$((ROOT_SIZE_MIB * 2048))
    TOTAL_SECTORS=$((ROOT_START_SEC + ROOT_SECTORS + 2048))

    # 2. Build FAT32 ESP with BOOTX64.EFI via mtools (completely rootless)
    truncate -s "${ESP_SIZE_MIB}M" "$ESP_IMG"
    mkfs.vfat -F 32 -n "FURRBYTEESP" -i F0000001 "$ESP_IMG" >/dev/null
    MTOOLS_SKIP_CHECK=1 mmd -i "$ESP_IMG" ::/EFI ::/EFI/BOOT ::/EFI/furrbyte
    MTOOLS_SKIP_CHECK=1 mcopy -i "$ESP_IMG" "${LFS}/boot/efi-bootx64.efi" ::/EFI/BOOT/BOOTX64.EFI
    MTOOLS_SKIP_CHECK=1 mcopy -i "$ESP_IMG" "${LFS}/boot/efi-bootx64.efi" ::/EFI/furrbyte/grubx64.efi

    # 3. Build ext4 root filesystem preserving subuid UID/GID/symlinks via podman unshare mke2fs -d
    truncate -s "${ROOT_SIZE_MIB}M" "$ROOT_IMG"
    podman unshare mke2fs -q -t ext4 -L "$FURRBYTE_ROOT_LABEL" -U "f0000001-0001-4000-a000-000000000003" -d "$STAGE_ROOT" "$ROOT_IMG"
    e2fsck -fn "$ROOT_IMG"

    # 4. Assemble full GPT disk image
    TMP_DISK="${STEP_BUILD_DIR}/${IMG_NAME}.tmp"
    truncate -s 0 "$TMP_DISK"
    truncate -s "$((TOTAL_SECTORS * 512))" "$TMP_DISK"
    sfdisk --no-reread "$TMP_DISK" << EOF
label: gpt
label-id: ${FURRBYTE_DISK_GUID}
unit: sectors
first-lba: 2048

part1 : start=${ESP_START_SEC}, size=${ESP_SECTORS}, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, uuid=${FURRBYTE_ESP_PARTUUID}, name="FURRBYTE-ESP"
part2 : start=${ROOT_START_SEC}, size=${ROOT_SECTORS}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, uuid=${FURRBYTE_ROOT_PARTUUID}, name="FURRBYTE-ROOT"
EOF
    dd if="$ESP_IMG" of="$TMP_DISK" bs=1M seek="$((ESP_START_SEC / 2048))" conv=notrunc,sparse status=none
    dd if="$ROOT_IMG" of="$TMP_DISK" bs=1M seek="$((ROOT_START_SEC / 2048))" conv=notrunc,sparse status=none
    mv -f "$TMP_DISK" "${IMG_PATH}.building"
    ;;
  install)
    mv -f "${IMG_PATH}.building" "$IMG_PATH"
    (cd "$OUT_DIR" && sha256sum -- "$IMG_NAME" > "${IMG_NAME}.sha256")
    ;;
  post)
    test -s "$IMG_PATH"
    test -s "${IMG_PATH}.sha256"
    sfdisk_out="$(sfdisk -l "$IMG_PATH")"
    grep -q 'EFI System' <<<"$sfdisk_out"
    grep -q 'Linux filesystem' <<<"$sfdisk_out"
    podman unshare rm -rf "$STAGE_ROOT" "$ESP_IMG" "$ROOT_IMG"
    echo "M1_IMAGE_OK=${IMG_PATH}"
    ;;
esac

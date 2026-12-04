#!/usr/bin/env bash
# Furrbyte Linux Unified Initramfs Generator
# Supports:
#   - M8 Installed System: rd.luks.uuid=<UUID> -> cryptsetup open -> Btrfs subvol=@ -> switch_root
#   - M9 Live ISO: furrbyte.live=1 -> ISO9660 LABEL=FURRBYTE_LIVE -> SquashFS+Zstd + OverlayFS -> switch_root
# Built strictly from Furrbyte target rootfs binaries & DSOs (zero host binaries).
set -euo pipefail

ROOTFS="${1:?Usage: build-initramfs.sh <furrbyte-rootfs> <output-initramfs.img>}"
OUT_IMG="${2:?Usage: build-initramfs.sh <furrbyte-rootfs> <output-initramfs.img>}"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP"/{bin,sbin,usr/bin,usr/sbin,usr/lib,usr/lib/modules,lib64,dev,proc,sys,run,etc,newroot,mnt/live,mnt/usb,mnt/squash,mnt/overlay}
ln -sfn usr/lib "$TMP/lib"
ln -sfn ../lib/ld-linux-x86-64.so.2 "$TMP/lib64/ld-linux-x86-64.so.2"

copy_bin() {
  local rel="$1"
  local src="$ROOTFS/$rel"
  if [ ! -e "$src" ]; then
    echo "WARN: initramfs missing optional binary $rel" >&2
    return 0
  fi
  local dst="$TMP/$rel"
  mkdir -p "$(dirname "$dst")"
  cp -aL "$src" "$dst"
  # Copy all transitive shared library dependencies strictly from $ROOTFS
  local libs
  libs="$("$ROOTFS/usr/lib/ld-linux-x86-64.so.2" --inhibit-cache --library-path "$ROOTFS/usr/lib" --list "$src" 2>/dev/null \
    | awk '/=>/ {print $3} /^\t\// {print $1}' | sort -u || true)"
  for lib in $libs; do
    [ -n "$lib" ] || continue
    local lrel="${lib#/}"
    # Normalize /lib/ -> usr/lib/
    lrel="${lrel#lib/}"
    if [ -e "$ROOTFS/usr/lib/$(basename "$lib")" ]; then
      [ -e "$TMP/usr/lib/$(basename "$lib")" ] || cp -aL "$ROOTFS/usr/lib/$(basename "$lib")" "$TMP/usr/lib/$(basename "$lib")"
    elif [ -e "$ROOTFS/$lrel" ]; then
      mkdir -p "$(dirname "$TMP/$lrel")"
      [ -e "$TMP/$lrel" ] || cp -aL "$ROOTFS/$lrel" "$TMP/$lrel"
    fi
  done
}

# Copy loader & essential libraries (cryptsetup OpenSSL providers + libgcc_s)
cp -aL "$ROOTFS/usr/lib/ld-linux-x86-64.so.2" "$TMP/usr/lib/ld-linux-x86-64.so.2"
for extra in libgcc_s.so.1 libnss_files.so.2 libpthread.so.0; do
  if [ -e "$ROOTFS/usr/lib/$extra" ]; then
    cp -aL "$ROOTFS/usr/lib/$extra" "$TMP/usr/lib/$extra"
  fi
done
if [ -d "$ROOTFS/usr/lib/ossl-modules" ]; then
  mkdir -p "$TMP/usr/lib/ossl-modules"
  cp -aL "$ROOTFS/usr/lib/ossl-modules/." "$TMP/usr/lib/ossl-modules/"
fi

for b in \
  usr/bin/bash usr/bin/sh usr/bin/mount usr/bin/umount usr/bin/mkdir usr/bin/sleep \
  usr/bin/cat usr/bin/grep usr/bin/sed usr/bin/ls usr/bin/echo usr/bin/chmod \
  usr/bin/btrfs usr/sbin/blkid usr/sbin/switch_root usr/sbin/cryptsetup \
  usr/sbin/dmsetup usr/sbin/losetup usr/sbin/modprobe usr/sbin/insmod usr/libexec/furrbyte-askpass; do
  copy_bin "$b"
done

KREL="$(ls -1 "$ROOTFS/usr/lib/modules" 2>/dev/null | sort -V | tail -n 1 || true)"
if [ -n "$KREL" ]; then
  for mod in kernel/fs/exfat/exfat.ko.zst kernel/fs/ntfs3/ntfs3.ko.zst; do
    mod_src="$ROOTFS/usr/lib/modules/$KREL/$mod"
    if [ -f "$mod_src" ]; then
      base="$(basename "$mod" .zst)"
      "$ROOTFS/usr/lib/ld-linux-x86-64.so.2" --inhibit-cache --library-path "$ROOTFS/usr/lib" \
        "$ROOTFS/usr/bin/zstd" -dq -c "$mod_src" > "$TMP/usr/lib/modules/$base"
    else
      echo "WARN: missing optional initramfs module $mod_src" >&2
    fi
  done
fi

ln -sfn /usr/bin/bash "$TMP/bin/sh"
ln -sfn /usr/bin/bash "$TMP/bin/bash"

cat > "$TMP/init" <<'EOF'
#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /run/cryptsetup /dev/mapper

CMDLINE="$(cat /proc/cmdline)"
log_msg() {
  printf '%s\n' "$1"
  if [ -c /dev/ttyS0 ] && grep -qE '^ttyS0[[:space:]]' /proc/consoles 2>/dev/null; then
    case " $CMDLINE " in
      *" console=tty0 "*)
        printf '%s\n' "$1" > /dev/ttyS0 2>/dev/null || true
        ;;
    esac
  fi
}

LUKS_UUID=""
ROOT_DEV=""
ROOT_FLAGS="subvol=@"
LIVE_MODE="0"

for arg in $CMDLINE; do
  case "$arg" in
    rd.luks.uuid=*) LUKS_UUID="${arg#rd.luks.uuid=}" ;;
    root=*) ROOT_DEV="${arg#root=}" ;;
    rootflags=*) ROOT_FLAGS="${arg#rootflags=}" ;;
    furrbyte.live=1) LIVE_MODE="1" ;;
  esac
done

log_msg "[furrbyte-initramfs] Booting Furrbyte Linux (live=${LIVE_MODE}, luks=${LUKS_UUID:-none})"

if [ "$LIVE_MODE" = "1" ]; then
  log_msg "[furrbyte-initramfs] Waiting for FURRBYTE_LIVE media..."
  [ -f /lib/modules/exfat.ko ] && insmod /lib/modules/exfat.ko 2>/dev/null || true
  [ -f /lib/modules/ntfs3.ko ] && insmod /lib/modules/ntfs3.ko 2>/dev/null || true
  LIVE_MOUNTED=0
  mount_live_readonly() {
    type="$(blkid -c /dev/null -o value -s TYPE "$1" 2>/dev/null)" || return 1
    case "$type" in
      iso9660|vfat|exfat|ext2) opts=ro ;;
      ext3|ext4) opts=ro,noload ;;
      btrfs) opts=ro,nologreplay ;;
      ntfs|ntfs3) type=ntfs3; opts=ro ;;
      *) return 1 ;;
    esac
    mount -t "$type" -o "$opts" "$1" "$2" 2>/dev/null
  }
  USB_MOUNTED=0
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    LIVE_DEV="$(blkid -c /dev/null -L FURRBYTE_LIVE 2>/dev/null || true)"
    if [ -n "$LIVE_DEV" ] && mount_live_readonly "$LIVE_DEV" /mnt/live; then
      log_msg "[furrbyte-initramfs] Mounted Live media directly from $LIVE_DEV"
      LIVE_MOUNTED=1
      break
    fi
    for part in $(blkid -c /dev/null -o device 2>/dev/null || true); do
      case "$part" in
        /dev/loop*|/dev/dm-*|/dev/ram*) continue ;;
      esac
      mount_live_readonly "$part" /mnt/usb || continue
      FOUND_ISO=""
      for cand in /mnt/usb/furrbyte*.iso /mnt/usb/*furrbyte*.iso /mnt/usb/*/*furrbyte*.iso /mnt/usb/*.iso /mnt/usb/*/*.iso; do
        [ -f "$cand" ] || continue
        lbl="$(blkid -c /dev/null -o value -s LABEL "$cand" 2>/dev/null || true)"
        if [ "$lbl" = "FURRBYTE_LIVE" ]; then
          FOUND_ISO="$cand"
          break
        fi
      done
      if [ -n "$FOUND_ISO" ]; then
        LOOP_DEV="$(losetup -r -f --show "$FOUND_ISO" 2>/dev/null || true)"
        if [ -n "$LOOP_DEV" ] && mount -t iso9660 -o ro "$LOOP_DEV" /mnt/live 2>/dev/null; then
          log_msg "[furrbyte-initramfs] Mounted Live ISO file $FOUND_ISO from $part via $LOOP_DEV"
          USB_MOUNTED=1
          LIVE_MOUNTED=1
          break
        fi
        [ -n "$LOOP_DEV" ] && losetup -d "$LOOP_DEV" 2>/dev/null || true
      fi
      umount /mnt/usb 2>/dev/null || true
    done
    [ "$LIVE_MOUNTED" = "1" ] && break
    sleep 1
  done
  if [ "$LIVE_MOUNTED" != "1" ]; then
    log_msg "[furrbyte-initramfs] ERROR: FURRBYTE_LIVE media not found! Dropping to emergency shell."
    exec /bin/sh
  fi
  mount -t squashfs -o ro,loop /mnt/live/live/filesystem.squashfs /mnt/squash
  mount -t tmpfs -o mode=0755 tmpfs /mnt/overlay
  mkdir -p /mnt/overlay/upper /mnt/overlay/work
  mount -t overlay overlay -o lowerdir=/mnt/squash,upperdir=/mnt/overlay/upper,workdir=/mnt/overlay/work /newroot
  mount -t tmpfs -o mode=0755 tmpfs /run
  mkdir -p /run/furrbyte-live
  mount --move /mnt/live /run/furrbyte-live || true
  if [ "$USB_MOUNTED" = "1" ]; then
    mkdir -p /run/furrbyte-usb
    mount --move /mnt/usb /run/furrbyte-usb || true
  fi
elif [ -n "$LUKS_UUID" ]; then
  log_msg "[furrbyte-initramfs] Waiting for LUKS2 device UUID=${LUKS_UUID}..."
  ENC_DEV=""
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    ENC_DEV="$(blkid -c /dev/null -U "$LUKS_UUID" 2>/dev/null || true)"
    [ -n "$ENC_DEV" ] && break
    sleep 1
  done
  if [ -z "$ENC_DEV" ]; then
    log_msg "[furrbyte-initramfs] ERROR: LUKS2 UUID=${LUKS_UUID} not found! Dropping to shell."
    exec /bin/sh
  fi
  # Silence kernel printk chatter (e.g. USB webcam/Bluetooth enumeration) so it
  # cannot overwrite the LUKS2 disk unlock prompt on physical consoles.
  echo "1 4 1 7" > /proc/sys/kernel/printk 2>/dev/null || true
  sleep 1
  UNLOCKED=0
  for attempt in 1 2 3 4 5; do
    if [ -x /usr/libexec/furrbyte-askpass ]; then
      PASS="$(/usr/libexec/furrbyte-askpass "$ENC_DEV" "$attempt" || true)"
    else
      printf '\n============================================================\n'
      printf '  Furrbyte Linux — Encrypted Disk Unlock (LUKS2)\n'
      printf '============================================================\n'
      printf '  Enter your disk encryption password and press Enter.\n\n'
      printf 'Furrbyte LUKS2 passphrase (%s): ' "$ENC_DEV"
      IFS= read -r PASS || PASS=""
      echo ""
    fi
    if printf '%s' "$PASS" | cryptsetup open --key-file - --type luks2 "$ENC_DEV" furrbyte_root; then
      UNLOCKED=1
      break
    else
      printf '\033[1;31m  [!] Incorrect disk password — please try again (attempt %s/5).\033[0m\n' "$attempt" > /dev/tty0 2>/dev/null || true
      log_msg "LUKS2_UNLOCK_FAILED (attempt $attempt)"
    fi
  done
  echo "4 4 1 7" > /proc/sys/kernel/printk 2>/dev/null || true
  if [ "$UNLOCKED" != "1" ]; then
    log_msg "[furrbyte-initramfs] ERROR: Too many failed LUKS2 attempts. Dropping to rescue shell."
    exec /bin/sh
  fi
  printf '\033[1;32m  [OK] Disk unlocked! Booting Furrbyte Linux...\033[0m\n\n' > /dev/tty0 2>/dev/null || true
  log_msg "LUKS2_UNLOCK_OK=1"
  mount -t btrfs -o "${ROOT_FLAGS},rw" /dev/mapper/furrbyte_root /newroot
  mkdir -p /newroot/home /newroot/var/log /newroot/.snapshots
  mount -t btrfs -o subvol=@home,compress=zstd:1,noatime,rw /dev/mapper/furrbyte_root /newroot/home || true
  mount -t btrfs -o subvol=@var-log,compress=zstd:1,noatime,rw /dev/mapper/furrbyte_root /newroot/var/log || true
  mount -t btrfs -o subvol=@snapshots,compress=zstd:1,noatime,rw /dev/mapper/furrbyte_root /newroot/.snapshots || true
else
  mount -o rw "${ROOT_DEV:-/dev/vda2}" /newroot
fi

mount --move /dev /newroot/dev 2>/dev/null || true
mount --move /proc /newroot/proc 2>/dev/null || true
mount --move /sys /newroot/sys 2>/dev/null || true
mount --move /run /newroot/run 2>/dev/null || true
exec switch_root /newroot /sbin/init
EOF
chmod 0755 "$TMP/init"
# Strip setuid/setgid bits and normalize ownership to 0:0 (initramfs runs as PID 1 root)
chmod -R a-s "$TMP"

mkdir -p "$(dirname "$OUT_IMG")"
(cd "$TMP" && find . -print0 | cpio --null -ov --format=newc -R 0:0 2>/dev/null | gzip -9 > "$OUT_IMG")
ls -lh "$OUT_IMG"
echo "FURRBYTE_INITRAMFS_BUILT_OK=1"

#!/usr/bin/env bash
set -euo pipefail

# Furrbyte M1 Stage 4.2: Rootfs configuration, systemd enablement, furuser, and GRUB UEFI payload
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

case "$PHASE" in
  extract)
    require_executable /usr/lib/systemd/systemd
    require_executable /usr/bin/grub-mkstandalone
    require_nonempty_file /boot/vmlinuz-6.18.10-furrbyte
    ;;
  configure)
    require_executable /usr/sbin/useradd
    require_executable /usr/sbin/chpasswd
    require_executable /usr/bin/systemctl
    ;;
  build)
    mkdir -p /boot/efi /boot/grub /etc/systemd/system/getty.target.wants /home
    ;;
  install)
    cat > /etc/os-release << "EOF"
NAME="Furrbyte Linux"
VERSION="M1-dev"
ID=furrbyte
PRETTY_NAME="Furrbyte Linux M1 (Bootstrap)"
VERSION_ID="m1"
HOME_URL="https://github.com/Furrbyte/FurrbyteOS"
EOF

    printf 'furrbyte\n' > /etc/hostname

    cat > /etc/hosts << "EOF"
127.0.0.1  localhost furrbyte
::1        localhost ip6-localhost ip6-loopback
EOF

    cat > /etc/locale.conf << "EOF"
LANG=C.UTF-8
EOF

    cat > /etc/vconsole.conf << "EOF"
KEYMAP=us
EOF

    cat > /etc/shells << "EOF"
/bin/sh
/bin/bash
/usr/bin/bash
EOF

    cat > /etc/profile << "EOF"
export PATH=/usr/local/bin:/usr/bin:/usr/sbin
export LANG=C.UTF-8
export PAGER=/usr/bin/less
export EDITOR=/usr/bin/vi
if [ "$(id -u)" -eq 0 ]; then
  PS1='\u@\h:\w# '
else
  PS1='\u@\h:\w\$ '
fi
EOF

    cat > /etc/fstab << EOF
# <file system>                                   <mount point> <type> <options>                    <dump> <pass>
PARTUUID=${FURRBYTE_ROOT_PARTUUID}  /             ext4   defaults,noatime              0      1
PARTUUID=${FURRBYTE_ESP_PARTUUID}   /boot/efi     vfat   umask=0077,shortname=winnt    0      0
EOF

    # Ensure /sbin/init points cleanly to systemd
    ln -sfv ../lib/systemd/systemd /usr/sbin/init

    # Create primary unprivileged user (UID 1000) and set non-empty M1 passwords
    if ! getent group furuser >/dev/null 2>&1; then
      groupadd -g 1000 furuser
    fi
    if ! id -u furuser >/dev/null 2>&1; then
      useradd -m -u 1000 -g 1000 -G users -s /bin/bash furuser
    fi
    chown -R 1000:1000 /home/furuser
    chmod 0750 /home/furuser

    printf 'root:furrbyte-root\nfuruser:furrbyte\n' | chpasswd
    pwconv
    grpconv

    # Ensure clean console/serial login and fast offline boot under QEMU
    ln -sfv /usr/lib/systemd/system/getty@.service /etc/systemd/system/getty.target.wants/getty@tty1.service
    ln -sfv /usr/lib/systemd/system/serial-getty@.service /etc/systemd/system/getty.target.wants/serial-getty@ttyS0.service
    ln -sfv /usr/lib/systemd/system/multi-user.target /etc/systemd/system/default.target
    systemctl disable systemd-networkd-wait-online.service 2>/dev/null || true
    systemctl disable systemd-time-wait-sync.service 2>/dev/null || true

    if [ ! -s /etc/machine-id ]; then
      systemd-machine-id-setup
    fi
    mkdir -pv /var/lib/dbus
    ln -sfv /etc/machine-id /var/lib/dbus/machine-id

    cat > /boot/grub/grub.cfg << EOF
set default=0
set timeout=1

serial --unit=0 --speed=115200
terminal_input serial console
terminal_output serial console

menuentry "Furrbyte Linux M1 (6.18.10-furrbyte)" {
    search --no-floppy --label --set=root ${FURRBYTE_ROOT_LABEL}
    echo "GRUB: Booting Furrbyte Linux M1 (6.18.10-furrbyte)..."
    linux /boot/vmlinuz-6.18.10-furrbyte root=PARTUUID=${FURRBYTE_ROOT_PARTUUID} ro console=tty0 console=ttyS0,115200n8 systemd.show_status=true
}
EOF

    grub-mkstandalone \
      -O x86_64-efi \
      -o /boot/efi-bootx64.efi \
      --modules="part_gpt ext2 fat search search_label search_fs_uuid linux normal serial terminal terminfo configfile echo all_video efi_gop" \
      "boot/grub/grub.cfg=/boot/grub/grub.cfg"
    ;;
  post)
    require_nonempty_file /etc/os-release
    require_nonempty_file /etc/fstab
    require_nonempty_file /etc/machine-id
    require_nonempty_file /boot/grub/grub.cfg
    require_nonempty_file /boot/efi-bootx64.efi
    test -x /sbin/init
    id -u furuser | grep -qx '1000'
    ;;
esac

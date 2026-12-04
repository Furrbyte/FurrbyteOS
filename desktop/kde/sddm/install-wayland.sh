#!/bin/sh
set -eu

stage=${1:?Usage: install-wayland.sh <branding-package-staging-directory>}
kde=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
generator_dir="$stage/usr/lib/systemd/user-environment-generators"

install -Dm644 "$kde/sddm/10-furrbyte-wayland.conf" "$stage/etc/sddm.conf.d/10-furrbyte-wayland.conf"
install -Dm755 "$kde/systemd/70-furrbyte-vmware-cursor" "$stage/usr/libexec/furrbyte-vmware-cursor"
install -d -m755 "$generator_dir"
ln -sfn ../../../libexec/furrbyte-vmware-cursor "$generator_dir/70-furrbyte-vmware-cursor"

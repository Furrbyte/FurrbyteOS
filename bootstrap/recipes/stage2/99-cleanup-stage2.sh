#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 7.13: Cleanup temporary tools and .la files inside chroot.
if [ "$(id -u)" -ne 0 ] || [ ! -f /usr/bin/bash ]; then
  echo "ERROR: Must execute inside rootless chroot namespace as UID 0." >&2
  exit 2
fi

rm -rf /usr/share/{info,man,doc}/*
find /usr/{lib,libexec} -name '*.la' -delete
rm -rf /tools

echo "STAGE2_CLEANUP_OK"

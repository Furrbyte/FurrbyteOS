#!/usr/bin/env bash
set -euo pipefail

# Provision WSL2 Debian as the isolated Furrbyte M1 Linux build host.
# Must be run inside the WSL2 Debian guest as root (e.g. `wsl -d furrbyte-builder -u root -- bash ...`).

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: Run this provisioning script as root inside WSL2 Debian." >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
BUILD_USER="${FURRBYTE_BUILD_USER:-furbuild}"

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y --no-install-recommends \
  bash \
  binutils \
  bison \
  build-essential \
  ca-certificates \
  catatonit \
  coreutils \
  curl \
  dbus-user-session \
  diffutils \
  dosfstools \
  e2fsprogs \
  fdisk \
  findutils \
  fuse-overlayfs \
  g++ \
  gawk \
  gcc \
  gnupg \
  grep \
  gzip \
  m4 \
  make \
  mtools \
  netavark \
  ovmf \
  passt \
  patch \
  perl \
  podman \
  python3 \
  python3-pytest \
  qemu-system-x86 \
  sed \
  slirp4netns \
  tar \
  texinfo \
  uidmap \
  xz-utils

# LFS 13.0 host requirements: /bin/sh -> bash, /usr/bin/awk -> gawk
ln -sf /usr/bin/bash /bin/sh
update-alternatives --set awk /usr/bin/gawk 2>/dev/null || ln -sf /usr/bin/gawk /usr/bin/awk

if ! id "$BUILD_USER" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$BUILD_USER"
fi

if getent group kvm >/dev/null 2>&1; then
  usermod -aG kvm "$BUILD_USER"
fi

# Configure subuid/subgid ranges for rootless Podman
if ! grep -q "^${BUILD_USER}:" /etc/subuid 2>/dev/null; then
  usermod --add-subuids 100000-165535 --add-subgids 100000-165535 "$BUILD_USER"
fi

cat >/etc/profile.d/furrbyte-sbin.sh <<'EOF'
case ":${PATH}:" in
  *:/usr/sbin:*) ;;
  *) PATH="${PATH}:/usr/sbin" ;;
esac
export PATH
EOF

cat >/etc/wsl.conf <<EOF
[boot]
systemd=true

[user]
default=${BUILD_USER}
EOF

WORKSPACE="/home/${BUILD_USER}/furrbyte-workspace"

su - "$BUILD_USER" -c "PYTHONPATH='${REPO_ROOT}/build/engine' python3 -m furrbyte_build workspace-check --workspace '${WORKSPACE}' --init"
su - "$BUILD_USER" -c "'${REPO_ROOT}/bootstrap/scripts/prepare-host.sh' --workspace '${WORKSPACE}'"
if [ "$(cat /proc/1/comm 2>/dev/null || true)" = "systemd" ]; then
  su - "$BUILD_USER" -c "podman info >/dev/null"
else
  echo "INFO: /etc/wsl.conf enables systemd=true on next WSL start; run 'wsl.exe --terminate furrbyte-builder' and verify 'podman info' as '${BUILD_USER}'."
fi

echo "SUCCESS: WSL2 Debian build host provisioned for user '${BUILD_USER}'."

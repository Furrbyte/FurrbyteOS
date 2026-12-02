#!/usr/bin/env bash
set -euo pipefail

# Execute a script inside rootless podman-unshare chroot against a separate working rootfs copy.
# Never mutates the baseline M1 rootfs unless explicitly passed (which this script rejects).

if [ "$#" -lt 3 ]; then
  echo "Usage: $0 <workspace> <work-rootfs> <chroot-cmd...>" >&2
  exit 2
fi

WORKSPACE="$(cd -- "$1" && pwd)"
WORK_ROOTFS="$(cd -- "$2" && pwd)"
shift 2

if [ "$WORK_ROOTFS" = "${WORKSPACE}/rootfs" ]; then
  echo "ERROR: Refusing to mutate baseline M1 rootfs (${WORK_ROOTFS}); use a separate work copy." >&2
  exit 2
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
JOBS="${JOBS:-$(nproc)}"
OFFLINE_NET="${AUDIT_OFFLINE_NET:-0}"
AUDIT_BUILD="${WORKSPACE}/build/m1-audit"
mkdir -p "$AUDIT_BUILD" "${WORKSPACE}/logs/m1-audit" "${WORKSPACE}/artifacts/m1-audit" "${WORKSPACE}/rust-sources" "${WORKSPACE}/test-sources"

UNSHARE_FLAGS=(--mount --pid --fork)
if [ "$OFFLINE_NET" = "1" ]; then
  UNSHARE_FLAGS+=(--net)
fi

exec podman unshare unshare "${UNSHARE_FLAGS[@]}" bash -s \
  "$WORK_ROOTFS" "${WORKSPACE}/sources" "${WORKSPACE}/test-sources" "${WORKSPACE}/rust-sources" "$AUDIT_BUILD" "${REPO_ROOT}/bootstrap/recipes" "$JOBS" "$@" << 'OUTER_EOF'
set -euo pipefail
LFS="$1"
SOURCES_HOST="$2"
TEST_SOURCES_HOST="$3"
RUST_SOURCES_HOST="$4"
BUILD_HOST="$5"
RECIPES_HOST="$6"
JOBS="$7"
shift 7

mkdir -p "$LFS"/{dev,dev/pts,dev/shm,proc,sys,run,tmp,sources,test-sources,rust-sources,build,recipes}
chmod 1777 "$LFS/tmp"

mount -t tmpfs -o mode=0755 tmpfs "$LFS/dev"
mkdir -p "$LFS/dev/pts" "$LFS/dev/shm"
for n in null zero full random urandom tty; do
  touch "$LFS/dev/$n"
  mount --bind "/dev/$n" "$LFS/dev/$n"
done
ln -sf /proc/self/fd "$LFS/dev/fd"
ln -sf /proc/self/fd/0 "$LFS/dev/stdin"
ln -sf /proc/self/fd/1 "$LFS/dev/stdout"
ln -sf /proc/self/fd/2 "$LFS/dev/stderr"
mount -t devpts devpts "$LFS/dev/pts" -o newinstance,ptmxmode=0666,mode=0620,gid=5
ln -sf pts/ptmx "$LFS/dev/ptmx"
mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$LFS/dev/shm"
mount -t proc proc "$LFS/proc"
mount --rbind /sys "$LFS/sys"
mount -t tmpfs -o mode=0755 tmpfs "$LFS/run"

mount --bind "$SOURCES_HOST" "$LFS/sources"
mount -o remount,ro,bind "$LFS/sources"
mount --bind "$TEST_SOURCES_HOST" "$LFS/test-sources"
mount -o remount,ro,bind "$LFS/test-sources"
mount --bind "$RUST_SOURCES_HOST" "$LFS/rust-sources"
mount -o remount,ro,bind "$LFS/rust-sources"
mount --bind "$BUILD_HOST" "$LFS/build"
mount --bind "$RECIPES_HOST" "$LFS/recipes"
mount -o remount,ro,bind "$LFS/recipes" 2>/dev/null || true

exec chroot "$LFS" /usr/bin/env -i \
  HOME=/root \
  TMPDIR=/tmp \
  TERM=xterm-256color \
  LC_ALL=POSIX \
  FORCE_UNSAFE_CONFIGURE=1 \
  SOURCES_DIR=/sources \
  TEST_SOURCES_DIR=/test-sources \
  RUST_SOURCES_DIR=/rust-sources \
  AUDIT_BUILD_DIR=/build \
  JOBS="$JOBS" \
  MAKEFLAGS="-j$JOBS" \
  PATH=/usr/bin:/usr/sbin \
  "$@"
OUTER_EOF

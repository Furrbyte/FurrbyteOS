#!/usr/bin/env bash
# Shared helper functions for Furrbyte M1 chroot recipes (Stage 2 / Stage 3 / Stage 4).

umask 022

chroot_recipe_init() {
  if [ "$#" -ne 1 ]; then
    echo "ERROR: Expected single phase argument (extract|configure|build|install|post)." >&2
    exit 2
  fi
  PHASE="$1"
  case "$PHASE" in
    extract|configure|build|install|post) ;;
    *)
      echo "ERROR: Unsupported build phase '$PHASE'." >&2
      exit 2
      ;;
  esac

  if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Chroot recipe expects UID 0 inside user namespace (got $(id -u))." >&2
    exit 2
  fi
  if [ ! -f /usr/bin/bash ] || [ ! -d /sources ]; then
    echo "ERROR: Chroot recipe must execute strictly inside target rootfs with /sources mounted." >&2
    exit 2
  fi

  : "${SOURCES_DIR:?SOURCES_DIR must be set}"
  : "${STEP_BUILD_DIR:?STEP_BUILD_DIR must be set}"
  JOBS="${JOBS:-20}"
}

reset_chroot_build_dir() {
  rm -rf -- "${STEP_BUILD_DIR:?}/"*
  mkdir -p -- "$STEP_BUILD_DIR"
}

require_nonempty_file() {
  local f="$1"
  if [ ! -f "$f" ] || [ ! -s "$f" ]; then
    echo "ERROR: Expected non-empty file missing: $f" >&2
    exit 1
  fi
}

require_executable() {
  local f="$1"
  if [ ! -x "$f" ]; then
    echo "ERROR: Expected executable missing: $f" >&2
    exit 1
  fi
}

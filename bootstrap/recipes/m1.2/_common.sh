#!/usr/bin/env bash
# Shared helper functions for M1.2 LFS 13.0-systemd Chapter 5 recipes.

umask 022

m12_init() {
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

  if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: Refusing M1.2 build recipe as host root (uid == 0)." >&2
    exit 2
  fi

  : "${FURRBYTE_WORKSPACE:?FURRBYTE_WORKSPACE must be set}"
  : "${LFS:?LFS must be set}"
  : "${LFS_TGT:?LFS_TGT must be set}"
  : "${SOURCES_DIR:?SOURCES_DIR must be set}"
  : "${STEP_BUILD_DIR:?STEP_BUILD_DIR must be set}"
  JOBS="${JOBS:-6}"

  assert_under_workspace "$LFS"
  assert_under_workspace "$LFS/tools"
  assert_under_workspace "$STEP_BUILD_DIR"
}

assert_under_workspace() {
  local target_path ws_real parent_dir target_real
  target_path="$1"
  ws_real="$(realpath -m -- "$FURRBYTE_WORKSPACE")"
  if [ -e "$target_path" ]; then
    target_real="$(realpath -- "$target_path")"
  else
    parent_dir="$(dirname -- "$target_path")"
    mkdir -p -- "$parent_dir"
    target_real="$(realpath -- "$parent_dir")/$(basename -- "$target_path")"
  fi
  case "$target_real" in
    "$ws_real"/*) ;;
    *)
      echo "ERROR: Safety check failed: path '$target_real' escapes workspace '$ws_real'." >&2
      exit 2
      ;;
  esac
}

reset_step_build_dir() {
  assert_under_workspace "$STEP_BUILD_DIR"
  rm -rf -- "$STEP_BUILD_DIR"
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

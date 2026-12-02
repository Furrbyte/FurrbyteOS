#!/usr/bin/env bash
# Shared helper functions for M1.3 LFS 13.0-systemd Chapter 6 recipes.

SCRIPT_DIR_M13="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../m1.2/_common.sh
source "${SCRIPT_DIR_M13}/../m1.2/_common.sh"

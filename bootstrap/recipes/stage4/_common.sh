#!/usr/bin/env bash
# Shared helper functions for Stage 4 (kernel-boot) recipes.

SCRIPT_DIR_S4="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../stage2/_common.sh
source "${SCRIPT_DIR_S4}/../stage2/_common.sh"

FURRBYTE_ESP_PARTUUID="f0000001-0001-4000-a000-000000000001"
FURRBYTE_ROOT_PARTUUID="f0000001-0001-4000-a000-000000000002"
FURRBYTE_DISK_GUID="f0000001-0001-4000-a000-000000000000"
FURRBYTE_ROOT_LABEL="FURRBYTE_ROOT"

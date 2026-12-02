"""Unit tests for Stage 4 kernel config and M1.6 boot verification tooling."""

from __future__ import annotations

import importlib.util
from pathlib import Path


REAL_REPO = Path(__file__).resolve().parents[2]
KERNEL_CONFIG = REAL_REPO / "system" / "kernel" / "m1-x86_64.config"
VERIFY_BOOT_SH = REAL_REPO / "bootstrap" / "scripts" / "verify-boot.sh"
VERIFY_QEMU_BOOT_PY = REAL_REPO / "tests" / "boot" / "verify_qemu_boot.py"


def _load_verify_qemu_boot():
    spec = importlib.util.spec_from_file_location("verify_qemu_boot", VERIFY_QEMU_BOOT_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_m1_kernel_config_enables_required_boot_and_systemd_options() -> None:
    assert KERNEL_CONFIG.is_file()
    lines = set(KERNEL_CONFIG.read_text(encoding="utf-8").splitlines())
    required = (
        "CONFIG_EFI_STUB=y",
        "CONFIG_EFI_PARTITION=y",
        "CONFIG_EXT4_FS=y",
        "CONFIG_VFAT_FS=y",
        "CONFIG_VIRTIO_BLK=y",
        "CONFIG_SERIAL_8250_CONSOLE=y",
        "CONFIG_CGROUPS=y",
        "CONFIG_DEVTMPFS=y",
    )
    for opt in required:
        assert opt in lines, f"Missing required kernel option: {opt}"


def test_strip_ansi_removes_escape_sequences_and_carriage_returns() -> None:
    mod = _load_verify_qemu_boot()
    sample = (
        "\x1b[!p\x1b]3008;start=abc;user=root\x1b\\\x1bP+q6E616D65\x1b\\"
        "\x1b[?2004l\x1b[0;32m[  OK  ]\x1b[0m Started \x1b]0;furrbyte\x07systemd\r\n"
    )
    assert mod.strip_ansi(sample) == "[  OK  ] Started systemd\n"


def test_verify_boot_script_exists_and_uses_lf_line_endings() -> None:
    assert VERIFY_BOOT_SH.is_file()
    data = VERIFY_BOOT_SH.read_bytes()
    assert b"\r" not in data
    assert "verify_qemu_boot.py" in data.decode("utf-8")

"""Unit tests for furrbyte_build.host_check."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from furrbyte_build.host_check import parse_version, run_host_check, version_gte
from furrbyte_build.models import CheckStatus


@dataclass
class FakeHostProbe:
    """Deterministic HostProbe implementation for unit tests."""

    _os_name: str = "Linux"
    _arch: str = "x86_64"
    _kernel: str = "6.12.0-furrbyte-host"
    _uid: int | None = 1000
    _ram_bytes: int | None = 16 * 1024**3
    _disk_bytes: int | None = 100 * 1024**3
    _commands: dict[str, str] = field(default_factory=dict)
    _symlinks: dict[str, str] = field(default_factory=dict)
    _paths: set[str] = field(default_factory=set)

    def os_name(self) -> str:
        return self._os_name

    def architecture(self) -> str:
        return self._arch

    def kernel_version(self) -> str:
        return self._kernel

    def uid(self) -> int | None:
        return self._uid

    def total_ram_bytes(self) -> int | None:
        return self._ram_bytes

    def which(self, command: str) -> str | None:
        return f"/usr/bin/{command}" if command in self._commands else None

    def run_version_cmd(self, args: list[str]) -> str | None:
        cmd_name = Path(args[0]).name
        return self._commands.get(cmd_name)

    def read_symlink_target(self, path: str) -> str | None:
        return self._symlinks.get(path)

    def path_exists(self, path: str) -> bool:
        return path in self._paths

    def disk_free_bytes(self, path: Path) -> int | None:
        return self._disk_bytes


def _compliant_linux_probe() -> FakeHostProbe:
    commands = {
        "bash": "GNU bash, version 5.2.21(1)-release",
        "ld": "GNU ld (GNU Binutils) 2.42",
        "bison": "bison (GNU Bison) 3.8.2",
        "chown": "chown (GNU coreutils) 9.5",
        "diff": "diff (GNU diffutils) 3.10",
        "find": "find (GNU findutils) 4.10.0",
        "gawk": "GNU Awk 5.3.0",
        "gcc": "gcc (Debian 14.2.0) 14.2.0",
        "g++": "g++ (Debian 14.2.0) 14.2.0",
        "grep": "grep (GNU grep) 3.11",
        "gzip": "gzip 1.13",
        "m4": "m4 (GNU M4) 1.4.19",
        "make": "GNU Make 4.4.1",
        "patch": "GNU patch 2.7.6",
        "perl": "version='5.40.0';",
        "python3": "Python 3.13.1",
        "sed": "sed (GNU sed) 4.9",
        "tar": "tar (GNU tar) 1.35",
        "makeinfo": "texi2any (GNU texinfo) 7.1",
        "xz": "xz (XZ Utils) 5.6.2",
        "curl": "curl 8.10.1",
        "gpg": "gpg (GnuPG) 2.4.5",
        "qemu-system-x86_64": "QEMU emulator version 9.1.0",
        "sfdisk": "sfdisk from util-linux 2.40.2",
        "mkfs.vfat": "mkfs.fat 4.2",
        "mcopy": "mcopy (GNU mtools) 4.0.44",
        "mke2fs": "mke2fs 1.47.1",
        "yacc": "bison -y",
    }
    symlinks = {
        "/bin/sh": "/usr/bin/bash",
        "/usr/bin/awk": "/usr/bin/gawk",
    }
    paths = {
        "/usr/bin/yacc",
        "/usr/share/OVMF/OVMF_CODE_4M.fd",
        "/dev/kvm",
    }
    return FakeHostProbe(_commands=commands, _symlinks=symlinks, _paths=paths)


def _check_map(report) -> dict[str, object]:
    return {chk.id: chk for chk in report.checks}


def test_parse_version_and_comparison() -> None:
    assert parse_version("gcc (Ubuntu 13.3.0-6ubuntu2) 13.3.0") == (13, 3, 0)
    assert parse_version("6.18.10-furrbyte") == (6, 18, 10)
    assert parse_version("version='5.42.0';") == (5, 42, 0)
    assert parse_version("no version here") is None

    assert version_gte((5, 4, 0), (5, 4)) is True
    assert version_gte((5, 4), (5, 4, 0)) is True
    assert version_gte((3, 14, 0), (3, 11)) is True
    assert version_gte((3, 9, 18), (3, 11)) is False
    assert version_gte((4, 9), (5, 4)) is False


def test_compliant_linux_host_passes() -> None:
    probe = _compliant_linux_probe()
    report = run_host_check(probe=probe, workspace=Path("/var/tmp/furrbyte-ws"))

    assert report.passed is True
    assert report.summary[CheckStatus.FAIL.value] == 0
    checks = _check_map(report)
    assert checks["os-linux"].status == CheckStatus.PASS
    assert checks["non-root-uid"].status == CheckStatus.PASS
    assert checks["symlink-bin-sh"].status == CheckStatus.PASS
    assert checks["ovmf-firmware"].status == CheckStatus.PASS
    assert checks["kvm-acceleration"].status == CheckStatus.PASS
    assert checks["workspace-disk-space"].status == CheckStatus.PASS


def test_windows_host_fails() -> None:
    probe = FakeHostProbe(_os_name="Windows", _arch="AMD64", _kernel="10.0.26300", _uid=None)
    report = run_host_check(probe=probe)

    assert report.passed is False
    checks = _check_map(report)
    assert checks["os-linux"].status == CheckStatus.FAIL
    assert checks["arch-x86_64"].status == CheckStatus.PASS
    assert checks["non-root-uid"].status == CheckStatus.SKIP
    assert checks["tool-gcc"].status == CheckStatus.FAIL


def test_non_x86_64_architecture_fails() -> None:
    probe = _compliant_linux_probe()
    probe._arch = "aarch64"
    report = run_host_check(probe=probe)

    assert report.passed is False
    assert _check_map(report)["arch-x86_64"].status == CheckStatus.FAIL


def test_linux_root_uid_fails() -> None:
    probe = _compliant_linux_probe()
    probe._uid = 0
    report = run_host_check(probe=probe)

    assert report.passed is False
    assert _check_map(report)["non-root-uid"].status == CheckStatus.FAIL


def test_dash_bin_sh_symlink_fails() -> None:
    probe = _compliant_linux_probe()
    probe._symlinks["/bin/sh"] = "/usr/bin/dash"
    report = run_host_check(probe=probe)

    assert report.passed is False
    assert _check_map(report)["symlink-bin-sh"].status == CheckStatus.FAIL


def test_missing_and_outdated_tools_fail() -> None:
    probe = _compliant_linux_probe()
    del probe._commands["bison"]
    probe._commands["gcc"] = "gcc 4.9.4"
    probe._commands["python3"] = "Python 3.9.18"
    probe._commands["make"] = "GNU Make 3.81"

    report = run_host_check(probe=probe)
    assert report.passed is False

    checks = _check_map(report)
    assert checks["tool-bison"].status == CheckStatus.FAIL
    assert checks["tool-gcc"].status == CheckStatus.FAIL
    assert checks["tool-python3"].status == CheckStatus.FAIL
    assert checks["tool-make"].status == CheckStatus.FAIL

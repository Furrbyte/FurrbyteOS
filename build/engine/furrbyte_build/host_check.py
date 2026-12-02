"""Host build readiness checks aligned with LFS 13.0 and M1 UEFI/QEMU requirements."""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from furrbyte_build.models import CheckResult, CheckStatus, HostReport

_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")

OVMF_CANDIDATE_PATHS: tuple[str, ...] = (
    "/usr/share/OVMF/OVMF_CODE_4M.fd",
    "/usr/share/OVMF/OVMF_CODE.fd",
    "/usr/share/edk2/ovmf/OVMF_CODE.fd",
    "/usr/share/edk2-ovmf/x64/OVMF_CODE.fd",
    "/usr/share/qemu/OVMF.fd",
)


@dataclass(frozen=True, slots=True)
class ToolRequirement:
    """Definition of a required host build tool and minimum version."""

    check_id: str
    commands: tuple[str, ...]
    version_args: tuple[str, ...]
    min_version: tuple[int, ...] | None
    required_for_pass: bool = True


REQUIRED_TOOLS: tuple[ToolRequirement, ...] = (
    ToolRequirement("tool-bash", ("bash",), ("--version",), (3, 2)),
    ToolRequirement("tool-ld", ("ld",), ("--version",), (2, 13, 1)),
    ToolRequirement("tool-bison", ("bison",), ("--version",), (2, 7)),
    ToolRequirement("tool-chown", ("chown",), ("--version",), (8, 1)),
    ToolRequirement("tool-diff", ("diff",), ("--version",), (2, 8, 1)),
    ToolRequirement("tool-find", ("find",), ("--version",), (4, 2, 31)),
    ToolRequirement("tool-gawk", ("gawk",), ("--version",), (4, 0, 1)),
    ToolRequirement("tool-gcc", ("gcc",), ("--version",), (5, 4)),
    ToolRequirement("tool-gxx", ("g++",), ("--version",), (5, 4)),
    ToolRequirement("tool-grep", ("grep",), ("--version",), (2, 5, 1)),
    ToolRequirement("tool-gzip", ("gzip",), ("--version",), (1, 3, 12)),
    ToolRequirement("tool-m4", ("m4",), ("--version",), (1, 4, 10)),
    ToolRequirement("tool-make", ("make",), ("--version",), (4, 0)),
    ToolRequirement("tool-patch", ("patch",), ("--version",), (2, 5, 4)),
    ToolRequirement("tool-perl", ("perl",), ("-V:version",), (5, 8, 8)),
    ToolRequirement("tool-python3", ("python3",), ("--version",), (3, 11)),
    ToolRequirement("tool-sed", ("sed",), ("--version",), (4, 1, 5)),
    ToolRequirement("tool-tar", ("tar",), ("--version",), (1, 22)),
    ToolRequirement("tool-makeinfo", ("makeinfo",), ("--version",), (5, 0)),
    ToolRequirement("tool-xz", ("xz",), ("--version",), (5, 0, 0)),
    ToolRequirement("tool-curl", ("curl",), ("--version",), None),
    ToolRequirement("tool-gpg", ("gpg",), ("--version",), None),
    ToolRequirement("tool-qemu", ("qemu-system-x86_64",), ("--version",), None),
)

IMAGE_TOOLS: tuple[ToolRequirement, ...] = (
    ToolRequirement("image-sfdisk", ("sfdisk",), ("--version",), None, required_for_pass=False),
    ToolRequirement("image-mkfs-vfat", ("mkfs.vfat",), ("--help",), None, required_for_pass=False),
    ToolRequirement("image-mcopy", ("mcopy",), ("--version",), None, required_for_pass=False),
    ToolRequirement("image-mke2fs", ("mke2fs",), ("-V",), None, required_for_pass=False),
)


def parse_version(text: str) -> tuple[int, ...] | None:
    """Extract the first dotted numeric version tuple from `text`."""
    if not text:
        return None
    match = _VERSION_RE.search(text)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def version_gte(actual: tuple[int, ...], minimum: tuple[int, ...]) -> bool:
    """Return True if `actual >= minimum`, zero-padding shorter version tuples."""
    max_len = max(len(actual), len(minimum))
    padded_actual = actual + (0,) * (max_len - len(actual))
    padded_min = minimum + (0,) * (max_len - len(minimum))
    return padded_actual >= padded_min


class HostProbe(Protocol):
    """Abstraction over system inspections for deterministic testing."""

    def os_name(self) -> str: ...
    def architecture(self) -> str: ...
    def kernel_version(self) -> str: ...
    def uid(self) -> int | None: ...
    def total_ram_bytes(self) -> int | None: ...
    def which(self, command: str) -> str | None: ...
    def run_version_cmd(self, args: list[str]) -> str | None: ...
    def read_symlink_target(self, path: str) -> str | None: ...
    def path_exists(self, path: str) -> bool: ...
    def disk_free_bytes(self, path: Path) -> int | None: ...


class SystemHostProbe:
    """Live system probe backed by local OS primitives."""

    def os_name(self) -> str:
        return platform.system()

    def architecture(self) -> str:
        return platform.machine()

    def kernel_version(self) -> str:
        return platform.release()

    def uid(self) -> int | None:
        return os.getuid() if hasattr(os, "getuid") else None

    def total_ram_bytes(self) -> int | None:
        if self.os_name() == "Linux":
            try:
                page_size = os.sysconf("SC_PAGE_SIZE")
                phys_pages = os.sysconf("SC_PHYS_PAGES")
                if page_size > 0 and phys_pages > 0:
                    return int(page_size * phys_pages)
            except (OSError, ValueError):
                pass
            try:
                with open("/proc/meminfo", encoding="utf-8") as fh:
                    for line in fh:
                        if line.startswith("MemTotal:"):
                            kb = int(line.split()[1])
                            return kb * 1024
            except OSError:
                return None
        if self.os_name() == "Windows":
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return int(stat.ullTotalPhys)
        return None

    def which(self, command: str) -> str | None:
        found = shutil.which(command)
        if found or self.os_name() != "Linux":
            return found
        return shutil.which(command, path="/usr/sbin:/sbin")

    def run_version_cmd(self, args: list[str]) -> str | None:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        combined = f"{proc.stdout}\n{proc.stderr}".strip()
        if proc.returncode != 0 and not combined:
            return None
        # Windows Store app execution aliases exit 9009 with empty or store prompt text.
        if proc.returncode == 9009:
            return None
        return combined

    def read_symlink_target(self, path: str) -> str | None:
        p = Path(path)
        if not p.exists() and not p.is_symlink():
            return None
        try:
            return str(p.resolve())
        except OSError:
            return None

    def path_exists(self, path: str) -> bool:
        return Path(path).exists()

    def disk_free_bytes(self, path: Path) -> int | None:
        current = path
        while not current.exists():
            parent = current.parent
            if parent == current:
                return None
            current = parent
        try:
            return shutil.disk_usage(current).free
        except OSError:
            return None


def _check_tool(probe: HostProbe, req: ToolRequirement) -> CheckResult:
    """Validate presence and optional minimum version for a host command."""
    resolved_cmd: str | None = None
    for candidate in req.commands:
        found = probe.which(candidate)
        if found:
            resolved_cmd = found
            break

    fail_or_warn = CheckStatus.FAIL if req.required_for_pass else CheckStatus.WARN
    if not resolved_cmd:
        return CheckResult(
            id=req.check_id,
            status=fail_or_warn,
            summary=f"Missing tool: {' / '.join(req.commands)}",
            details={"commands": list(req.commands)},
        )

    output = probe.run_version_cmd([resolved_cmd, *req.version_args])
    if output is None:
        return CheckResult(
            id=req.check_id,
            status=fail_or_warn,
            summary=f"Tool '{resolved_cmd}' failed to execute",
            details={"path": resolved_cmd},
        )

    if req.min_version is None:
        return CheckResult(
            id=req.check_id,
            status=CheckStatus.PASS,
            summary=f"Found '{resolved_cmd}'",
            details={"path": resolved_cmd},
        )

    parsed = parse_version(output)
    min_str = ".".join(str(x) for x in req.min_version)
    if parsed is None:
        return CheckResult(
            id=req.check_id,
            status=fail_or_warn,
            summary=f"Could not parse version for '{resolved_cmd}' (expected >= {min_str})",
            details={"path": resolved_cmd, "output": output.splitlines()[0] if output else ""},
        )

    actual_str = ".".join(str(x) for x in parsed)
    if not version_gte(parsed, req.min_version):
        return CheckResult(
            id=req.check_id,
            status=fail_or_warn,
            summary=f"{req.commands[0]} {actual_str} < required {min_str}",
            details={"path": resolved_cmd, "version": actual_str, "required": min_str},
        )

    return CheckResult(
        id=req.check_id,
        status=CheckStatus.PASS,
        summary=f"{req.commands[0]} {actual_str} (>= {min_str})",
        details={"path": resolved_cmd, "version": actual_str},
    )


def run_host_check(
    probe: HostProbe | None = None,
    workspace: Path | None = None,
) -> HostReport:
    """Inspect host OS, architecture, user privileges, tools, symlinks, and resources."""
    p = probe if probe is not None else SystemHostProbe()
    host_os = p.os_name()
    arch = p.architecture()
    kernel_ver_raw = p.kernel_version()
    uid = p.uid()
    checks: list[CheckResult] = []

    # 1. Operating System
    if host_os == "Linux":
        checks.append(CheckResult("os-linux", CheckStatus.PASS, "Host OS is Linux"))
    else:
        checks.append(
            CheckResult(
                "os-linux",
                CheckStatus.FAIL,
                (
                    f"Host OS is {host_os}; Furrbyte M1 requires an x86_64 Linux build host. "
                    "See docs/development/build-guide.md."
                ),
                {"host_os": host_os},
            )
        )

    # 2. CPU Architecture
    if arch.lower() in ("x86_64", "amd64"):
        checks.append(CheckResult("arch-x86_64", CheckStatus.PASS, f"Host architecture is {arch}"))
    else:
        checks.append(
            CheckResult(
                "arch-x86_64",
                CheckStatus.FAIL,
                f"Unsupported host architecture '{arch}'; expected x86_64",
                {"architecture": arch},
            )
        )

    # 3. Privilege / UID safety check
    if host_os != "Linux":
        checks.append(
            CheckResult("non-root-uid", CheckStatus.SKIP, f"POSIX UID check skipped on {host_os}")
        )
    elif uid == 0:
        checks.append(
            CheckResult(
                "non-root-uid",
                CheckStatus.FAIL,
                "Running as root (uid == 0) is forbidden for Furrbyte M1 builds",
            )
        )
    else:
        checks.append(
            CheckResult(
                "non-root-uid",
                CheckStatus.PASS,
                f"Running unprivileged (uid={uid})",
                {"uid": uid},
            )
        )

    # 4. Linux Kernel version (>= 5.4)
    if host_os != "Linux":
        checks.append(
            CheckResult(
                "linux-kernel-version",
                CheckStatus.SKIP,
                f"Linux kernel version check skipped on {host_os}",
            )
        )
    else:
        parsed_kernel = parse_version(kernel_ver_raw)
        if parsed_kernel is not None and version_gte(parsed_kernel, (5, 4)):
            checks.append(
                CheckResult(
                    "linux-kernel-version",
                    CheckStatus.PASS,
                    f"Linux kernel {kernel_ver_raw} (>= 5.4)",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "linux-kernel-version",
                    CheckStatus.FAIL,
                    f"Linux kernel '{kernel_ver_raw}' does not satisfy >= 5.4",
                )
            )

    # 5. Required LFS + QEMU build tools
    for req in REQUIRED_TOOLS:
        checks.append(_check_tool(p, req))

    # 6. Linux LFS symlinks
    if host_os != "Linux":
        for cid in ("symlink-bin-sh", "symlink-usr-bin-awk", "yacc-present"):
            checks.append(
                CheckResult(cid, CheckStatus.SKIP, f"POSIX symlink check skipped on {host_os}")
            )
    else:
        sh_target = p.read_symlink_target("/bin/sh")
        if sh_target and Path(sh_target).name == "bash":
            checks.append(
                CheckResult("symlink-bin-sh", CheckStatus.PASS, f"/bin/sh -> {sh_target}")
            )
        else:
            checks.append(
                CheckResult(
                    "symlink-bin-sh",
                    CheckStatus.FAIL,
                    f"/bin/sh must point to bash (found: {sh_target})",
                )
            )

        awk_target = p.read_symlink_target("/usr/bin/awk")
        if awk_target and Path(awk_target).name == "gawk":
            checks.append(
                CheckResult("symlink-usr-bin-awk", CheckStatus.PASS, f"/usr/bin/awk -> {awk_target}")
            )
        else:
            checks.append(
                CheckResult(
                    "symlink-usr-bin-awk",
                    CheckStatus.FAIL,
                    f"/usr/bin/awk must point to gawk (found: {awk_target})",
                )
            )

        if p.path_exists("/usr/bin/yacc") or p.which("yacc"):
            checks.append(CheckResult("yacc-present", CheckStatus.PASS, "yacc command available"))
        else:
            checks.append(
                CheckResult(
                    "yacc-present",
                    CheckStatus.FAIL,
                    "/usr/bin/yacc (or yacc on PATH) is required by LFS",
                )
            )

    # 7. Rootless image tools + OVMF + KVM
    for req in IMAGE_TOOLS:
        checks.append(_check_tool(p, req))

    if host_os != "Linux":
        checks.append(CheckResult("ovmf-firmware", CheckStatus.SKIP, f"OVMF path check skipped on {host_os}"))
        checks.append(CheckResult("kvm-acceleration", CheckStatus.SKIP, f"KVM check skipped on {host_os}"))
    else:
        ovmf_found = next((path for path in OVMF_CANDIDATE_PATHS if p.path_exists(path)), None)
        if ovmf_found:
            checks.append(
                CheckResult("ovmf-firmware", CheckStatus.PASS, f"Found OVMF firmware: {ovmf_found}")
            )
        else:
            checks.append(
                CheckResult(
                    "ovmf-firmware",
                    CheckStatus.WARN,
                    "OVMF UEFI firmware not found in standard paths; required for M1.6 QEMU UEFI boot",
                )
            )

        if p.path_exists("/dev/kvm"):
            checks.append(CheckResult("kvm-acceleration", CheckStatus.PASS, "/dev/kvm available"))
        else:
            checks.append(
                CheckResult(
                    "kvm-acceleration",
                    CheckStatus.WARN,
                    "/dev/kvm unavailable; QEMU tests will fall back to slower software TCG emulation",
                )
            )

    # 8. RAM & optional workspace disk space
    ram_bytes = p.total_ram_bytes()
    if ram_bytes is None:
        checks.append(CheckResult("system-ram", CheckStatus.WARN, "Unable to determine total system RAM"))
    else:
        ram_gib = ram_bytes / (1024**3)
        if ram_gib < 2.0:
            checks.append(
                CheckResult("system-ram", CheckStatus.FAIL, f"Insufficient RAM: {ram_gib:.1f} GiB (< 2.0 GiB)")
            )
        elif ram_gib < 4.0:
            checks.append(
                CheckResult(
                    "system-ram",
                    CheckStatus.WARN,
                    f"Low RAM: {ram_gib:.1f} GiB (< 4.0 GiB recommended for GCC/systemd builds)",
                )
            )
        else:
            checks.append(CheckResult("system-ram", CheckStatus.PASS, f"System RAM: {ram_gib:.1f} GiB"))

    if workspace is not None:
        free_bytes = p.disk_free_bytes(workspace)
        if free_bytes is None:
            checks.append(
                CheckResult(
                    "workspace-disk-space",
                    CheckStatus.WARN,
                    f"Unable to inspect free disk space for workspace {workspace}",
                )
            )
        else:
            free_gib = free_bytes / (1024**3)
            if free_gib < 40.0:
                checks.append(
                    CheckResult(
                        "workspace-disk-space",
                        CheckStatus.WARN,
                        f"Workspace free space {free_gib:.1f} GiB < 40.0 GiB recommended",
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        "workspace-disk-space",
                        CheckStatus.PASS,
                        f"Workspace free space: {free_gib:.1f} GiB",
                    )
                )

    summary = {status.value: 0 for status in CheckStatus}
    for check in checks:
        summary[check.status.value] += 1

    passed = summary[CheckStatus.FAIL.value] == 0
    return HostReport(
        host_os=host_os,
        architecture=arch,
        kernel_version=kernel_ver_raw,
        uid=uid,
        passed=passed,
        checks=checks,
        summary=summary,
    )

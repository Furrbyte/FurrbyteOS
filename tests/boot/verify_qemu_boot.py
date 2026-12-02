#!/usr/bin/env python3
"""M1.6 automated QEMU/OVMF+KVM UEFI boot, furuser login, reboot, and poweroff verification."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ANSI_RE = re.compile(
    r"\x1b\[[0-9;?<>=!]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1bP[^\x1b]*\x1b\\"
    r"|\x1b[@-Z\\-_]"
    r"|\r"
)


def strip_ansi(text: str) -> str:
    """Strip ANSI escape sequences and CR characters from serial output."""
    return ANSI_RE.sub("", text)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class SerialSession:
    """Interactive PTY controller for QEMU `-serial stdio` with full log capture."""

    def __init__(self, proc: subprocess.Popen[bytes], master_fd: int, log_path: Path) -> None:
        self.proc = proc
        self.master_fd = master_fd
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_file = self.log_path.open("w", encoding="utf-8", errors="replace", newline="\n")
        self.raw_history = ""
        self.clean_history = ""
        self.cursor = 0
        self.sel = selectors.DefaultSelector()
        self.sel.register(self.master_fd, selectors.EVENT_READ)

    def close(self) -> None:
        try:
            self.sel.unregister(self.master_fd)
        except Exception:
            pass
        try:
            os.close(self.master_fd)
        except OSError:
            pass
        self._log_file.close()
        self.log_path.write_text(strip_ansi(self.raw_history), encoding="utf-8", errors="replace", newline="\n")

    def _pump(self, timeout: float = 0.2) -> str:
        events = self.sel.select(timeout=timeout)
        if not events:
            return ""
        try:
            data = os.read(self.master_fd, 65536)
        except OSError:
            return ""
        if not data:
            return ""
        chunk = data.decode("utf-8", errors="replace")
        self.raw_history += chunk
        self.clean_history = strip_ansi(self.raw_history)
        self._log_file.write(strip_ansi(chunk))
        self._log_file.flush()
        return chunk

    def read_until(self, needle: str, timeout: float = 90.0) -> str:
        """Read clean serial output starting at `cursor` until `needle` appears."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pos = min(self.cursor, len(self.clean_history))
            idx = self.clean_history.find(needle, pos)
            if idx != -1:
                end = idx + len(needle)
                segment = self.clean_history[pos:end]
                self.cursor = end
                return segment
            if self.proc.poll() is not None:
                self._pump(0.1)
                pos = min(self.cursor, len(self.clean_history))
                idx = self.clean_history.find(needle, pos)
                if idx != -1:
                    end = idx + len(needle)
                    segment = self.clean_history[pos:end]
                    self.cursor = end
                    return segment
                raise RuntimeError(
                    f"QEMU exited early (rc={self.proc.returncode}) before matching {needle!r}. "
                    f"Tail: {self.clean_history[-1200:]!r}"
                )
            self._pump(0.25)
        raise TimeoutError(
            f"Timed out after {timeout}s waiting for {needle!r}. Tail: {self.clean_history[-1200:]!r}"
        )

    def drain(self, wait_s: float = 0.3) -> None:
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            self._pump(0.05)

    def send_line(self, line: str) -> None:
        os.write(self.master_fd, (line + "\n").encode("utf-8"))

    def run_cmd(self, cmd: str, timeout: float = 30.0) -> tuple[int, str]:
        """Execute a shell command on serial console and parse its exit status and output."""
        uid = int(time.monotonic() * 1000)
        marker = f"__FB_DONE_{uid}__"
        self.drain(0.15)
        self.cursor = len(self.clean_history)
        # Split the literal marker prefix across %s so serial PTY echo cannot false-match read_until.
        full_cmd = f"{cmd}; printf '\\n__FB_%s__=%d\\n' 'DONE_{uid}' $?"
        self.send_line(full_cmd)
        captured = self.read_until(f"{marker}=", timeout=timeout)
        tail = self.read_until("\n", timeout=5.0)
        rc_str = tail.strip()
        try:
            rc = int(rc_str)
        except ValueError as exc:
            raise RuntimeError(f"Failed parsing exit code from {tail!r} for {cmd!r}") from exc
        body = captured[: -len(f"{marker}=")]
        lines = body.splitlines()
        for idx, line in enumerate(lines):
            if f"DONE_{uid}" in line:
                lines = lines[idx + 1 :]
                break
        return rc, "\n".join(lines).strip()


def run_qemu_verification(
    *,
    workspace: Path,
    image_path: Path,
    ovmf_code: Path,
    ovmf_vars: Path,
    boot_timeout: float = 120.0,
    serial_log_path: Path | None = None,
    report_path_override: Path | None = None,
    milestone: str = "M1.6",
) -> dict[str, Any]:
    """Run full UEFI OVMF+KVM boot, furuser session, reboot, and poweroff checks."""
    ws = workspace.resolve()
    artifacts_dir = ws / "artifacts" / "m1.6"
    logs_dir = ws / "logs" / "m1.6"
    serial_log = serial_log_path.resolve() if serial_log_path else (logs_dir / "qemu-boot-serial.log")
    report_path = report_path_override.resolve() if report_path_override else (artifacts_dir / "verify-boot.json")
    serial_log.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    checks: list[dict[str, Any]] = []
    if not image_path.is_file():
        raise FileNotFoundError(f"Missing M1 disk image: {image_path}")
    if not ovmf_code.is_file() or not ovmf_vars.is_file():
        raise FileNotFoundError(f"Missing OVMF firmware files: {ovmf_code}, {ovmf_vars}")

    with tempfile.TemporaryDirectory(prefix="m1.6-qemu-", dir=str(ws / "tmp")) as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        vars_copy = tmp_dir / "OVMF_VARS.fd"
        shutil.copy2(ovmf_vars, vars_copy)

        qemu_img = shutil.which("qemu-img")
        if qemu_img:
            vm_disk = tmp_dir / "furrbyte-vm.qcow2"
            subprocess.run(
                [qemu_img, "create", "-q", "-f", "qcow2", "-F", "raw", "-b", str(image_path.resolve()), str(vm_disk)],
                check=True,
            )
            disk_format = "qcow2"
        else:
            vm_disk = tmp_dir / "furrbyte-vm.img"
            subprocess.run(["cp", "--sparse=always", str(image_path.resolve()), str(vm_disk)], check=True)
            disk_format = "raw"

        import pty

        master_fd, slave_fd = pty.openpty()
        qemu_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm",
            "-machine",
            "q35",
            "-cpu",
            "host",
            "-m",
            "2048",
            "-smp",
            "2",
            "-drive",
            f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive",
            f"if=pflash,format=raw,file={vars_copy}",
            "-drive",
            f"if=virtio,format={disk_format},file={vm_disk}",
            "-nographic",
            "-serial",
            "stdio",
            "-monitor",
            "none",
        ]
        proc = subprocess.Popen(
            qemu_cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=subprocess.STDOUT,
            close_fds=True,
        )
        os.close(slave_fd)
        session = SerialSession(proc, master_fd, serial_log)

        def record(cid: str, ok: bool, summary: str, details: dict[str, Any] | None = None) -> None:
            checks.append(
                {"id": cid, "status": "PASS" if ok else "FAIL", "summary": summary, "details": details or {}}
            )
            if not ok:
                raise AssertionError(f"[{cid}] {summary}")

        try:
            # 1. UEFI -> GRUB -> Kernel -> systemd -> furrbyte login:
            boot1_log = session.read_until("furrbyte login:", timeout=boot_timeout)
            has_grub = "GRUB" in session.clean_history
            has_kernel = "6.18.10-furrbyte" in session.clean_history or "Linux version" in session.clean_history
            has_systemd = "systemd" in session.clean_history
            record(
                "uefi-grub-kernel-systemd-boot1",
                has_grub and "furrbyte login:" in boot1_log,
                f"Boot 1 reached furrbyte login: (grub={has_grub}, kernel_banner={has_kernel}, systemd={has_systemd})",
            )

            # 2. Unprivileged user login (furuser / furrbyte)
            session.send_line("furuser")
            session.read_until("Password:", timeout=20.0)
            session.send_line("furrbyte")
            session.read_until("$ ", timeout=20.0)

            rc_id, out_id = session.run_cmd("id")
            record("furuser-identity", rc_id == 0 and "uid=1000(furuser)" in out_id and "gid=1000(furuser)" in out_id, f"id -> {out_id}")

            rc_un, out_un = session.run_cmd("uname -a")
            record("kernel-uname", rc_un == 0 and "6.18.10-furrbyte" in out_un and "x86_64" in out_un, f"uname -a -> {out_un}")

            rc_os, out_os = session.run_cmd("cat /etc/os-release")
            record("os-release", rc_os == 0 and "ID=furrbyte" in out_os, "Verified /etc/os-release has ID=furrbyte")

            rc_p1, out_p1 = session.run_cmd("ps -p 1 -o pid=,comm=")
            record("systemd-pid1", rc_p1 == 0 and "1" in out_p1 and "systemd" in out_p1, f"ps -p 1 -> {out_p1}")

            rc_sh, out_sh = session.run_cmd("ls / >/dev/null && bash --version | head -n1 && echo FURRBYTE_SHELL_OK")
            record("basic-commands", rc_sh == 0 and "FURRBYTE_SHELL_OK" in out_sh, f"Basic shell/coreutils OK: {out_sh.splitlines()[-1]}")

            rc_sf, out_sf = session.run_cmd("systemctl --failed --no-pager")
            record("systemd-zero-failed-units", rc_sf == 0 and "0 loaded units listed" in out_sf, f"systemctl --failed -> 0 loaded units")

            # Logout furuser -> login root for dmesg + real reboot
            session.send_line("exit")
            session.read_until("furrbyte login:", timeout=20.0)
            session.send_line("root")
            session.read_until("Password:", timeout=20.0)
            session.send_line("furrbyte-root")
            session.read_until("# ", timeout=20.0)

            rc_dm, out_dm = session.run_cmd("dmesg --level=emerg,alert,crit")
            record(
                "kernel-zero-critical-dmesg",
                rc_dm == 0 and out_dm.strip() == "",
                "dmesg --level=emerg,alert,crit empty" if out_dm.strip() == "" else f"Critical dmesg: {out_dm}",
            )

            # 3. Real guest reboot test through UEFI -> GRUB -> kernel -> systemd
            session.cursor = len(session.clean_history)
            session.send_line("systemctl reboot")
            boot2_log = session.read_until("furrbyte login:", timeout=boot_timeout)
            record(
                "guest-reboot-cycle",
                "furrbyte login:" in boot2_log,
                "Guest completed full systemctl reboot and returned to furrbyte login:",
            )

            # 4. Login after reboot and verify clean systemctl poweroff
            session.send_line("root")
            session.read_until("Password:", timeout=20.0)
            session.send_line("furrbyte-root")
            session.read_until("# ", timeout=20.0)
            rc_isr, out_isr = session.run_cmd("systemctl is-system-running || true")
            session.send_line("systemctl poweroff; exit")

            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                session._pump(0.2)
            rc_qemu = proc.poll()
            record(
                "guest-poweroff-clean",
                rc_qemu == 0,
                f"Guest systemctl poweroff terminated QEMU cleanly (rc={rc_qemu}, post-reboot state={out_isr})",
            )
            passed = True
        except Exception as exc:
            passed = False
            checks.append({"id": "boot-verification-error", "status": "FAIL", "summary": str(exc), "details": {}})
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            session.close()

    report = {
        "schema_version": 1,
        "milestone": milestone,
        "passed": passed,
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "image_path": str(image_path),
        "image_sha256": _sha256(image_path),
        "serial_log": str(serial_log),
        "checks": checks,
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Furrbyte UEFI GPT image in QEMU/OVMF+KVM.")
    parser.add_argument("--workspace", type=Path, required=True, help="Furrbyte build workspace.")
    parser.add_argument("--image", type=Path, default=None, help="Path to furrbyte disk image.")
    parser.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    parser.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    parser.add_argument("--timeout", type=float, default=120.0, help="Seconds to wait per boot cycle.")
    parser.add_argument("--serial-log", type=Path, default=None, help="Optional path for serial log output.")
    parser.add_argument("--report", type=Path, default=None, help="Optional path for JSON report output.")
    parser.add_argument("--milestone", type=str, default="M1.6", help="Milestone tag recorded in JSON report.")
    args = parser.parse_args()

    image_path = args.image or (args.workspace.resolve() / "artifacts" / "m1.5" / "furrbyte-m1-x86_64.img")
    report = run_qemu_verification(
        workspace=args.workspace,
        image_path=image_path,
        ovmf_code=args.ovmf_code,
        ovmf_vars=args.ovmf_vars,
        boot_timeout=args.timeout,
        serial_log_path=args.serial_log,
        report_path_override=args.report,
        milestone=args.milestone,
    )
    print(f"Verify Boot ({args.milestone}): {'PASS' if report['passed'] else 'FAIL'}")
    for c in report["checks"]:
        print(f"  [{c['status']:4s}] {c['id']}: {c['summary']}")
    print(f"  Serial Log: {report['serial_log']}")
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    sys.exit(main())

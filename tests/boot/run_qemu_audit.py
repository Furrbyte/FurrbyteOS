#!/usr/bin/env python3
"""Reusable disposable QEMU/OVMF+KVM guest runner for M1 audit & M2 Rust verification."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from verify_qemu_boot import SerialSession  # noqa: E402


def build_ext4_payload_disk(payload_dir: Path, img_path: Path, headroom_mib: int = 512) -> None:
    """Create a rootless ext4 data disk image populated from `payload_dir`."""
    du_proc = subprocess.run(
        ["podman", "unshare", "du", "-sm", str(payload_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    used_mib = int(du_proc.stdout.strip().split()[0])
    size_mib = max(256, used_mib + headroom_mib)
    subprocess.run(["truncate", "-s", f"{size_mib}M", str(img_path)], check=True)
    subprocess.run(
        ["podman", "unshare", "mke2fs", "-q", "-t", "ext4", "-L", "FURRBYTE_AUDIT", "-d", str(payload_dir), str(img_path)],
        check=True,
    )
    subprocess.run(["e2fsck", "-fn", str(img_path)], check=True, stdout=subprocess.DEVNULL)


def run_disposable_qemu_commands(
    *,
    workspace: Path,
    image_path: Path,
    payload_dir: Path,
    commands: list[tuple[str, str]],
    serial_log: Path,
    report_path: Path,
    login_user: str = "root",
    ovmf_code: Path = Path("/usr/share/OVMF/OVMF_CODE_4M.fd"),
    ovmf_vars: Path = Path("/usr/share/OVMF/OVMF_VARS_4M.fd"),
    memory_mib: int = 4096,
    smp: int = 8,
    cmd_timeout: float = 180.0,
    enable_network: bool = False,
) -> dict[str, Any]:
    """Boot disposable CoW overlay + attached ext4 /dev/vdb and run audit commands inside live Furrbyte."""
    import pty

    ws = workspace.resolve()
    serial_log.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    passed = False

    with tempfile.TemporaryDirectory(prefix="furrbyte-qemu-audit-", dir=str(ws / "tmp")) as tmp_str:
        tmp_dir = Path(tmp_str)
        vars_copy = tmp_dir / "OVMF_VARS.fd"
        shutil.copy2(ovmf_vars, vars_copy)

        qemu_img = shutil.which("qemu-img")
        if qemu_img:
            vm_disk = tmp_dir / "vm-root.qcow2"
            subprocess.run(
                [qemu_img, "create", "-q", "-f", "qcow2", "-F", "raw", "-b", str(image_path.resolve()), str(vm_disk)],
                check=True,
            )
            disk_format = "qcow2"
        else:
            vm_disk = tmp_dir / "vm-root.img"
            subprocess.run(["cp", "--sparse=always", str(image_path.resolve()), str(vm_disk)], check=True)
            vm_disk.chmod(0o644)
            disk_format = "raw"

        data_disk = tmp_dir / "audit-data.ext4"
        build_ext4_payload_disk(payload_dir.resolve(), data_disk)

        master_fd, slave_fd = pty.openpty()
        qemu_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm",
            "-machine",
            "q35",
            "-cpu",
            "host",
            "-m",
            str(memory_mib),
            "-smp",
            str(smp),
            "-drive",
            f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive",
            f"if=pflash,format=raw,file={vars_copy}",
            "-drive",
            f"if=virtio,format={disk_format},file={vm_disk}",
            "-drive",
            f"if=virtio,format=raw,file={data_disk}",
            *(["-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0"] if enable_network else []),
            "-nographic",
            "-serial",
            "stdio",
            "-monitor",
            "none",
        ]
        proc = subprocess.Popen(qemu_cmd, stdin=slave_fd, stdout=slave_fd, stderr=subprocess.STDOUT, close_fds=True)
        os.close(slave_fd)
        session = SerialSession(proc, master_fd, serial_log)

        try:
            session.read_until("furrbyte login:", timeout=120.0)
            # Always mount /dev/vdb as root first so both root and unprivileged furuser tests can read /mnt/audit
            session.send_line("root")
            session.read_until("Password:", timeout=20.0)
            session.send_line("furrbyte-root")
            session.read_until("# ", timeout=20.0)

            rc_mnt, out_mnt = session.run_cmd(
                "export LC_ALL=C.UTF-8 LANG=C.UTF-8; mkdir -p /mnt/audit && mount /dev/vdb /mnt/audit && chmod 0755 /mnt/audit"
            )
            if rc_mnt != 0:
                raise RuntimeError(f"Failed mounting /dev/vdb in guest (rc={rc_mnt}): {out_mnt}")

            if login_user != "root":
                session.send_line("exit")
                session.read_until("furrbyte login:", timeout=20.0)
                session.send_line("furuser")
                session.read_until("Password:", timeout=20.0)
                session.send_line("furrbyte")
                session.read_until("$ ", timeout=20.0)
                session.run_cmd("export LC_ALL=C.UTF-8 LANG=C.UTF-8")

            all_ok = True
            for cid, shell_cmd in commands:
                rc, out = session.run_cmd(shell_cmd, timeout=cmd_timeout)
                results.append({"id": cid, "command": shell_cmd, "returncode": rc, "output": out})
                if rc != 0:
                    all_ok = False

            if login_user != "root":
                session.send_line("exit")
                session.read_until("furrbyte login:", timeout=20.0)
                session.send_line("root")
                session.read_until("Password:", timeout=20.0)
                session.send_line("furrbyte-root")
                session.read_until("# ", timeout=20.0)

            session.run_cmd("umount /mnt/audit || true")
            session.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                session._pump(0.2)
            passed = all_ok and (proc.poll() == 0)
        except Exception as exc:
            results.append({"id": "qemu-audit-error", "command": "", "returncode": 1, "output": str(exc)})
            passed = False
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
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "image_path": str(image_path),
        "login_user": login_user,
        "passed": passed,
        "serial_log": str(serial_log),
        "results": results,
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run commands in disposable Furrbyte QEMU guest with /dev/vdb payload.")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--image", type=Path, default=None)
    parser.add_argument("--payload-dir", type=Path, required=True)
    parser.add_argument("--cmd", action="append", default=[], help="Named command id=cmd_line")
    parser.add_argument("--user", type=str, default="root", choices=("root", "furuser"))
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--network", action="store_true", help="Attach QEMU user-mode virtio-net NIC.")
    args = parser.parse_args()

    img = args.image or (args.workspace.resolve() / "artifacts" / "m1.5" / "furrbyte-m1-x86_64.img")
    cmds: list[tuple[str, str]] = []
    for raw in args.cmd:
        if "=" not in raw:
            raise ValueError(f"Expected --cmd id=command, got: {raw!r}")
        cid, cstr = raw.split("=", 1)
        cmds.append((cid, cstr))

    report = run_disposable_qemu_commands(
        workspace=args.workspace,
        image_path=img,
        payload_dir=args.payload_dir,
        commands=cmds,
        serial_log=args.log,
        report_path=args.report,
        login_user=args.user,
        cmd_timeout=args.timeout,
        enable_network=args.network,
    )
    print(f"QEMU Audit ({args.user}): {'PASS' if report['passed'] else 'FAIL'} -> {args.report}")
    for r in report["results"]:
        print(f"  [rc={r['returncode']}] {r['id']}")
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Furrbyte Linux M10 Graphical Polkit E2E Verification:
1. Boot UEFI Live ISO with VirtIO GPU, Audio, Network, QMP, and disposable virtual disk.
2. Start Plasma 6 Wayland session as `furuser` (`wheel`) with active `polkit-kde-authentication-agent-1`.
3. Verify privileged `furrbyte-pkg-gui` / `furrbyte-pkg-helper` operations (`verify-installed`, `repo-sync`,
   `remove` + `repo-install`) through real `pkexec` + KDE Polkit password dialog driven via QMP `send-key`.
4. Launch `furrbyte-installer-ui` on Wayland, trigger destructive format confirmation -> real `pkexec` ->
   real KDE Polkit password dialog -> complete GPT+ESP+LUKS2+Btrfs install of all 309 `.fur` packages.
5. Detach ISO, boot installed LUKS2+Btrfs disk, unlock passphrase, verify KDE Plasma desktop, `6.18.66` kernel,
   `OpenSSL 3.6.5`, `curl 8.23.0`, and clean poweroff.
"""
from __future__ import annotations

import argparse
import json
import os
import pty
import shlex
import shutil
import socket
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
from verify_m7_desktop import (  # noqa: E402
    QEMU_DESKTOP_DEVICES,
    ppm_to_png,
    qmp_screendump,
    start_graphical_test_session,
)


def qmp_send_key(qmp_sock: Path, qcodes: list[str]) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(10.0)
            s.connect(str(qmp_sock))
            with s.makefile("rb") as stream:
                if "QMP" not in json.loads(stream.readline()):
                    return False
                for command in (
                    {"execute": "qmp_capabilities"},
                    {
                        "execute": "send-key",
                        "arguments": {"keys": [{"type": "qcode", "data": k} for k in qcodes]},
                    },
                ):
                    s.sendall(json.dumps(command).encode() + b"\n")
                    resp = json.loads(stream.readline())
                    while "event" in resp:
                        resp = json.loads(stream.readline())
                    if "return" not in resp:
                        return False
            return True
    except (OSError, ValueError):
        return False


def qmp_type_password_enter(qmp_sock: Path, text: str) -> None:
    for ch in text:
        qmp_send_key(qmp_sock, [ch])
        time.sleep(0.05)
    time.sleep(0.15)
    qmp_send_key(qmp_sock, ["ret"])


def spawn_qemu(cmd: list[str], log_path: Path) -> tuple[subprocess.Popen[bytes], SerialSession]:
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(cmd, stdin=slave_fd, stdout=slave_fd, stderr=subprocess.STDOUT, close_fds=True)
    os.close(slave_fd)
    return proc, SerialSession(proc, master_fd, log_path)


def close_qemu(proc: subprocess.Popen[bytes], session: SerialSession) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    session.close()


def run_in_user_session(
    sess: SerialSession,
    unit: str,
    cmd_args: list[str],
    log_file: str | None = None,
) -> int:
    props = ["--setenv=QT_QPA_PLATFORM=wayland"]
    if log_file:
        props.extend([f"-p", f"StandardOutput=file:{log_file}", "-p", "StandardError=inherit"])
    inner = " ".join(
        [
            "export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus;",
            "systemd-run",
            "--user",
            f"--unit={unit}",
            "--collect",
            *props,
            "--",
            *[shlex.quote(a) for a in cmd_args],
        ]
    )
    rc, _ = sess.run_cmd(f"su -s /bin/sh furuser -c {shlex.quote(inner)}", timeout=30.0)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify M10 graphical Polkit auth in Furrbyte Live -> Installed boot.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log-dir", type=Path, required=True)
    ap.add_argument("--screenshots-dir", type=Path, required=True)
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    ap.add_argument("--disk-gib", type=int, default=12)
    args = ap.parse_args()

    ws = args.workspace.resolve()
    iso_path = args.iso.resolve()
    args.log_dir.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.screenshots_dir.mkdir(parents=True, exist_ok=True)

    disk_bytes = args.disk_gib * 1024 * 1024 * 1024
    target_serial = "FURRBYTE-VM-TGT-01"
    luks_pass = "furrbyte-alpha-luks2-pass"
    checks: list[dict[str, Any]] = []
    screenshots: list[str] = []

    def write_report(passed: bool) -> None:
        report = {
            "schema_version": 1,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "iso_path": str(iso_path),
            "passed": passed,
            "checks": checks,
            "screenshots": screenshots,
        }
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    def record(cid: str, ok: bool, summary: str) -> None:
        checks.append({"id": cid, "status": "PASS" if ok else "FAIL", "summary": summary})
        print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: {summary}", flush=True)
        if not ok:
            write_report(False)
            raise AssertionError(f"[{cid}] {summary}")

    def snap(sock: Path, name: str) -> str:
        ppm = args.screenshots_dir / f"{name}.ppm"
        png = args.screenshots_dir / f"{name}.png"
        ok = qmp_screendump(sock, ppm) and ppm_to_png(ppm, png)
        if ppm.exists():
            ppm.unlink()
        if ok:
            screenshots.append(str(png))
            return str(png)
        return ""

    passed = False
    with tempfile.TemporaryDirectory(prefix="furrbyte-m10-polkit-", dir=str(ws / "tmp")) as tmp_str:
        tmp = Path(tmp_str)
        vars_live = tmp / "OVMF_VARS_live.fd"
        vars_inst = tmp / "OVMF_VARS_inst.fd"
        live_qmp = tmp / "live.qmp"
        inst_qmp = tmp / "inst.qmp"
        shutil.copy2(args.ovmf_vars, vars_live)
        shutil.copy2(args.ovmf_vars, vars_inst)

        target_disk = tmp / "furrbyte-gui-target.img"
        with target_disk.open("wb") as handle:
            handle.truncate(disk_bytes)

        # --- PHASE 1: Live ISO -> Plasma 6 Wayland -> Polkit GUI Software Center + Installer ---
        live_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "8",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_live}",
            "-drive", f"id=cd0,if=none,media=cdrom,readonly=on,file={iso_path}",
            "-device", "ide-cd,drive=cd0,bootindex=1",
            "-drive", f"id=tgt0,if=none,format=raw,file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=2",
            "-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
            *QEMU_DESKTOP_DEVICES,
            "-qmp", f"unix:{live_qmp},server=on,wait=off",
        ]
        proc, sess = spawn_qemu(live_cmd, args.log_dir / "phase1-gui-polkit.log")
        try:
            sess.read_until("furrbyte login:", timeout=180.0)
            record("m10-live-boot", True, "UEFI Live ISO booted to login prompt")
            sess.send_line("root")
            sess.read_until("Password:", timeout=20.0)
            sess.send_line("furrbyte-root")
            sess.read_until("# ", timeout=20.0)

            rc_mount, _ = sess.run_cmd(
                "(mountpoint -q /run/furrbyte-live || (mkdir -p /run/furrbyte-live && mount -o ro LABEL=FURRBYTE_LIVE /run/furrbyte-live)) && "
                "id -nG furuser | tr ' ' '\\n' | grep -qx wheel && "
                "test -f /usr/share/polkit-1/actions/org.furrbyte.installer.policy && "
                "test -f /usr/share/polkit-1/actions/org.furrbyte.pkg.policy && "
                "test -f /usr/share/polkit-1/rules.d/40-furrbyte-admin.rules"
            )
            record("m10-polkit-policies-and-wheel", rc_mount == 0, "Verified wheel group, Polkit policies & admin rule on Live ISO")

            record("m10-live-plasma-started", start_graphical_test_session(sess) == 0, "Plasma 6 Wayland session started as furuser")

            # Wait for polkit-kde-authentication-agent-1 inside furuser session
            rc_agent, _ = sess.run_cmd(
                "for i in $(seq 1 25); do pgrep -u furuser -f polkit-kde-authentication-agent-1 && break; sleep 1; done; "
                "pgrep -u furuser -f polkit-kde-authentication-agent-1",
                timeout=35.0,
            )
            record("m10-kde-polkit-agent-active", rc_agent == 0, "KDE Polkit Authentication Agent active in furuser session")

            # Launch furrbyte-pkg-gui visibly inside furuser's active Wayland/systemd session
            rc_gui_start = run_in_user_session(sess, "m10-pkg-gui", ["/usr/bin/furrbyte-pkg-gui"], "/tmp/pkg-gui.log")
            time.sleep(4.0)
            s_pkg = snap(live_qmp, "m10-gui-software-center")
            record("m10-software-center-launched", rc_gui_start == 0 and bool(s_pkg), f"Launched furrbyte-pkg-gui on Plasma Wayland ({s_pkg})")

            # Trigger privileged pkexec helper action inside furuser's user session -> routes to KDE Polkit agent!
            rc_pkv = -1
            try:
                sess.run_cmd(
                    "rm -f /tmp/pk-verify.done /tmp/pk-verify.out && "
                    "cat <<'EOF' > /tmp/run-pk-verify.sh\n"
                    "#!/bin/sh\n"
                    "/usr/bin/pkexec /usr/libexec/furrbyte-pkg-helper verify-installed bc >/tmp/pk-verify.out 2>&1\n"
                    "echo $? > /tmp/pk-verify.done\n"
                    "EOF\n"
                    "chmod 0755 /tmp/run-pk-verify.sh"
                )
                run_in_user_session(sess, "m10-pk-verify", ["/bin/sh", "/tmp/run-pk-verify.sh"])
                time.sleep(3.0)
                snap(live_qmp, "m10-polkit-pkg-prompt")
                qmp_type_password_enter(live_qmp, "furrbyte")

                rc_pkv, _ = sess.run_cmd(
                    "for i in $(seq 1 35); do test -f /tmp/pk-verify.done && break; sleep 1; done; "
                    "cat /tmp/pk-verify.out; test \"$(cat /tmp/pk-verify.done)\" = 0 && grep -q 'VERIFY-INSTALLED PASS' /tmp/pk-verify.out",
                    timeout=50.0,
                )
            finally:
                if rc_pkv != 0:
                    sess.run_cmd("cat /tmp/pkg-gui.log 2>/dev/null; journalctl -b -u polkit -n 30 --no-pager")
            record("m10-software-center-polkit-verify", rc_pkv == 0, "Privileged furpkg verify-installed authenticated via GUI Polkit")

            # Also verify privileged repo-sync & package reinstall via pkexec helper on Wayland
            rc_pkr = -1
            try:
                sess.run_cmd(
                    "rm -f /tmp/pk-repo.done /tmp/pk-repo.out && "
                    "for i in $(seq 1 15); do ip -4 addr show | grep -q '10\\.0\\.2\\.' && break; sleep 1; done && "
                    "cat <<'EOF' > /tmp/run-pk-repo.sh\n"
                    "#!/bin/sh\n"
                    "{\n"
                    "  /usr/bin/pkexec /usr/libexec/furrbyte-pkg-helper repo-sync dev\n"
                    "  rc=$?; echo \"RC_SYNC=$rc\"\n"
                    "  if [ \"$rc\" = 0 ]; then /usr/bin/pkexec /usr/libexec/furrbyte-pkg-helper remove bc; rc=$?; echo \"RC_RM=$rc\"; fi\n"
                    "  if [ \"$rc\" = 0 ]; then /usr/bin/pkexec /usr/libexec/furrbyte-pkg-helper repo-install dev bc; rc=$?; echo \"RC_INST=$rc\"; fi\n"
                    "} >/tmp/pk-repo.out 2>&1\n"
                    "echo \"$rc\" > /tmp/pk-repo.done\n"
                    "EOF\n"
                    "chmod 0755 /tmp/run-pk-repo.sh"
                )
                run_in_user_session(sess, "m10-pk-repo", ["/bin/sh", "/tmp/run-pk-repo.sh"])
                time.sleep(2.5)
                rc_prompt, _ = sess.run_cmd("test ! -f /tmp/pk-repo.done && test ! -s /tmp/pk-repo.out && ! pgrep -x furpkg >/dev/null")
                if rc_prompt == 0:
                    qmp_type_password_enter(live_qmp, "furrbyte")
                rc_pkr, _ = sess.run_cmd(
                    "for i in $(seq 1 90); do test -f /tmp/pk-repo.done && break; sleep 1; done; "
                    "cat /tmp/pk-repo.out; test \"$(cat /tmp/pk-repo.done)\" = 0 && which bc && grep -q \"SYNCED 'dev'\" /tmp/pk-repo.out && grep -q 'packages=309' /tmp/pk-repo.out",
                    timeout=105.0,
                )
            finally:
                if rc_pkr != 0:
                    snap(live_qmp, "m10-debug-repo-fail")
                    sess.run_cmd("cat /tmp/pk-repo.out 2>/dev/null; ps -ef | grep -E 'pkexec|furpkg|furrbyte'; journalctl -b -u polkit -n 30 --no-pager")
            record("m10-software-center-polkit-repo-ops", rc_pkr == 0, "Privileged repo-sync (309 packages) + remove + TUF repo-install succeeded through Polkit")

            sess.run_cmd(
                "su -s /bin/sh furuser -c 'export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus; "
                "systemctl --user stop m10-pkg-gui.service || true'; pkill -u furuser -f furrbyte-pkg-gui || true; sleep 1"
            )

            # Launch furrbyte-installer-ui visibly in active Wayland user session with target disk prefill
            rc_inst_start = run_in_user_session(
                sess,
                "m10-inst-ui",
                [
                    "/usr/bin/furrbyte-installer-ui",
                    "--device", "/dev/vda",
                    "--serial", target_serial,
                    "--size-bytes", str(disk_bytes),
                    "--passphrase", luks_pass,
                ],
                "/tmp/inst-ui.log",
            )
            time.sleep(4.0)
            s_inst = snap(live_qmp, "m10-gui-installer-window")
            record("m10-installer-ui-launched", rc_inst_start == 0 and bool(s_inst), f"Launched furrbyte-installer-ui on Plasma Wayland ({s_inst})")

            # Trigger Format & Install (Ctrl+I -> confirm dialog -> Enter -> real pkexec KDE Polkit prompt -> 'furrbyte' + Enter)
            qmp_send_key(live_qmp, ["ctrl", "i"])
            time.sleep(1.5)
            snap(live_qmp, "m10-gui-installer-confirm")
            qmp_send_key(live_qmp, ["ret"])
            time.sleep(3.0)
            s_pol = snap(live_qmp, "m10-polkit-installer-prompt")
            record("m10-installer-polkit-prompt", bool(s_pol), "Captured KDE Polkit password dialog for furrbyte-installer")

            qmp_type_password_enter(live_qmp, "furrbyte")

            # Wait for furrbyte-installer triggered by the GUI + Polkit to start and complete
            rc_guinst, out_guinst = sess.run_cmd(
                "started=0; for i in $(seq 1 30); do pgrep -f '/usr/bin/furrbyte-installer install' >/dev/null && started=1 && break; sleep 1; done; "
                "echo INSTALLER_STARTED=$started; "
                "for i in $(seq 1 360); do pgrep -f '/usr/bin/furrbyte-installer install' >/dev/null || break; sleep 1; done; "
                "test \"$started\" = 1 && sleep 2 && blkid -o value -s TYPE /dev/vda2 && echo GUI_INSTALL_FINISHED=1",
                timeout=400.0,
            )
            if rc_guinst != 0:
                sess.run_cmd("cat /tmp/inst-ui.log 2>/dev/null; journalctl -b -u polkit -n 30 --no-pager")
            snap(live_qmp, "m10-gui-installer-complete")
            record(
                "m10-gui-polkit-destructive-install",
                rc_guinst == 0 and "INSTALLER_STARTED=1" in out_guinst and "crypto_LUKS" in out_guinst and "GUI_INSTALL_FINISHED=1" in out_guinst,
                "Graphical installer formatted GPT+ESP+LUKS2+Btrfs via live KDE Polkit prompt",
            )

            sess.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                sess._pump(0.2)
            record("m10-live-poweroff", proc.poll() == 0, f"Live ISO shut down cleanly (rc={proc.poll()})")
        finally:
            close_qemu(proc, sess)

        # --- PHASE 2: Detach Live ISO -> Boot Newly GUI-Installed LUKS2+Btrfs System ---
        inst_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "4",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_inst}",
            "-drive", f"id=tgt0,if=none,format=raw,file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=1",
            "-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
            *QEMU_DESKTOP_DEVICES,
            "-qmp", f"unix:{inst_qmp},server=on,wait=off",
        ]
        proc2, sess2 = spawn_qemu(inst_cmd, args.log_dir / "phase2-gui-installed-boot.log")
        try:
            sess2.read_until("Furrbyte LUKS2 passphrase", timeout=120.0)
            sess2.send_line(luks_pass)
            sess2.read_until("LUKS2_UNLOCK_OK=1", timeout=45.0)
            sess2.read_until("login:", timeout=120.0)
            record("m10-gui-installed-boot", True, "GUI-installed LUKS2+Btrfs system unlocked & booted without ISO")

            sess2.send_line("root")
            sess2.read_until("Password:", timeout=20.0)
            sess2.send_line("furrbyte-root")
            sess2.read_until("# ", timeout=20.0)

            rc_ver, out_ver = sess2.run_cmd(
                "uname -r && openssl version && curl --version | head -n 1 && "
                "id -nG furuser | tr ' ' '\\n' | grep -qx wheel && "
                "furpkg list --root / --allow-live-root | wc -l && "
                "for i in $(seq 1 20); do ip -4 addr show | grep -q '10\\.0\\.2\\.' && break; sleep 1; done && "
                "furpkg repo-sync --root / --allow-live-root --name dev && "
                "echo INSTALLED_VERSIONS_AND_TUF_OK=1"
            )
            record(
                "m10-installed-kernel-openssl-curl-tuf",
                rc_ver == 0
                and "6.18.66-furrbyte-alpha" in out_ver
                and "OpenSSL 3.6.5" in out_ver
                and "curl 8.23.0" in out_ver
                and "packages=309" in out_ver
                and "INSTALLED_VERSIONS_AND_TUF_OK=1" in out_ver,
                "Verified Linux 6.18.66, OpenSSL 3.6.5, curl 8.23.0, wheel group & live VPS TUF sync (309 packages)",
            )

            record("m10-installed-plasma-session", start_graphical_test_session(sess2) == 0, "Plasma 6 Wayland started cleanly on GUI-installed encrypted system")
            snap(inst_qmp, "m10-gui-installed-plasma")

            sess2.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc2.poll() is None and time.monotonic() < deadline:
                sess2._pump(0.2)
            record("m10-installed-poweroff", proc2.poll() == 0, f"Installed system powered off cleanly (rc={proc2.poll()})")
            passed = True
        except (AssertionError, RuntimeError, TimeoutError) as exc:
            if not checks or checks[-1]["status"] != "FAIL":
                checks.append({"id": "m10-gui-polkit", "status": "FAIL", "summary": str(exc)})
            print(str(exc), file=sys.stderr)
        finally:
            close_qemu(proc2, sess2)

    write_report(passed)
    print(f"M10 Graphical Polkit E2E Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

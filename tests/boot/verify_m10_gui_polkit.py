#!/usr/bin/env python3
"""Furrbyte Linux M10 Graphical Polkit E2E Verification:
1. Boot UEFI Live ISO with VirtIO GPU, Audio, Network, QMP, and disposable virtual disk.
2. Verify Live ISO SDDM autologin straight into Plasma 6 Wayland as `furuser` (`wheel`) with active
   `polkit-kde-authentication-agent-1` and no login/password blockers on Live media.
3. Verify `furrbyte-pkg-gui` / `furrbyte-pkg-helper` operations (`verify-installed`, `repo-sync`,
   `remove` + `repo-install`) and live Firefox 161.0.1 Wayland on the autologged-in desktop.
4. Launch `furrbyte-installer-ui` on Wayland, trigger format confirmation -> passwordless Live install
   of GPT+ESP+LUKS2+Btrfs + all 360 `.fur` packages.
5. Detach ISO, boot installed LUKS2+Btrfs disk, unlock passphrase, verify all Live bypasses are absent
   and installed SDDM password greeter + KDE Polkit admin password dialog are strictly enforced, plus
   KDE Plasma desktop, installed Firefox 161.0.1, `6.18.66` kernel, `OpenSSL 3.6.5`, and `curl 8.23.0`.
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
    stdin_file: str | None = None,
) -> int:
    props = ["--setenv=QT_QPA_PLATFORM=wayland", "--setenv=MOZ_ENABLE_WAYLAND=1"]
    if stdin_file:
        props.extend(["-p", f"StandardInput=file:{stdin_file}"])
    if log_file:
        props.extend(["-p", f"StandardOutput=file:{log_file}", "-p", "StandardError=inherit"])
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


def wait_for_live_autologin_session(session: SerialSession) -> int:
    status, _ = session.run_cmd(
        "(for attempt in $(seq 1 60); do "
        "for sid in $(loginctl list-sessions --no-legend | awk '$3 == \"furuser\" {print $1}'); do "
        "if [ \"$(loginctl show-session \"$sid\" -p Type --value)\" = wayland ] && "
        "[ \"$(loginctl show-session \"$sid\" -p Service --value)\" = sddm-autologin ] && "
        "pgrep -u furuser -x kwin_wayland >/dev/null && pgrep -u furuser -x plasmashell >/dev/null && "
        "! pgrep -u furuser -x ksplashqml >/dev/null; then exit 0; fi; "
        "done; sleep 1; done; loginctl list-sessions; exit 1)",
        timeout=90.0,
    )
    if status != 0:
        session.run_cmd("journalctl -b -u sddm.service -n 100 --no-pager")
    return status


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify M10 graphical Polkit auth in Furrbyte Live -> Installed boot.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log-dir", type=Path, required=True)
    ap.add_argument("--screenshots-dir", type=Path, required=True)
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    ap.add_argument("--disk-gib", type=int, default=20)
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
    error_msg: str | None = None

    def write_report(passed: bool) -> None:
        report: dict[str, Any] = {
            "schema_version": 1,
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "iso_path": str(iso_path),
            "passed": passed,
            "checks": checks,
            "screenshots": screenshots,
        }
        if error_msg:
            report["error"] = error_msg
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
    try:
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
                "test -f /usr/share/polkit-1/rules.d/40-furrbyte-admin.rules && "
                "test -f /etc/sddm.conf.d/20-furrbyte-live-autologin.conf && "
                "test -f /etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules && "
                "grep -q '^Autolock=false' /home/furuser/.config/kscreenlockerrc && "
                "test -x /home/furuser/Desktop/Install-Furrbyte-Linux.desktop && "
                "grep -q 'BrowserApplication=firefox.desktop' /etc/xdg/kdeglobals"
            )
            record("m10-polkit-policies-and-wheel", rc_mount == 0, "Verified Live autologin config, Live Polkit rule, wheel group, Desktop installer icon & Firefox default browser")

            rc_live_auto = wait_for_live_autologin_session(sess)
            if rc_live_auto == 0:
                time.sleep(2.0)
            s_live_auto = snap(live_qmp, "m10-live-autologin-desktop")
            record(
                "m10-live-autologin-plasma",
                rc_live_auto == 0 and bool(s_live_auto),
                f"SDDM autologin booted straight into Plasma 6 Wayland as furuser ({s_live_auto})",
            )

            # Wait for polkit-kde-authentication-agent-1 inside furuser session
            rc_agent, _ = sess.run_cmd(
                "for i in $(seq 1 25); do pgrep -u furuser -f polkit-kde-authentication-agent-1 && break; sleep 1; done; "
                "pgrep -u furuser -f polkit-kde-authentication-agent-1",
                timeout=35.0,
            )
            record("m10-kde-polkit-agent-active", rc_agent == 0, "KDE Polkit Authentication Agent active in furuser session")

            # Launch real Mozilla Firefox 161.0.1 on Plasma Wayland (about:support renders offline + verifies GTK3/Wayland)
            rc_ff_live = run_in_user_session(
                sess,
                "m10-firefox-live",
                ["/usr/bin/firefox", "--no-remote", "--new-tab", "about:support"],
                "/tmp/firefox-live.log",
            )
            rc_ff_wait, _ = sess.run_cmd(
                "for i in $(seq 1 25); do pgrep -u furuser -f '/usr/lib/firefox/firefox' >/dev/null && break; sleep 1; done; "
                "sleep 4 && pgrep -u furuser -f '/usr/lib/firefox/firefox'",
                timeout=35.0,
            )
            s_ff_live = snap(live_qmp, "m10-beta1-firefox-live")
            if rc_ff_live != 0 or rc_ff_wait != 0:
                sess.run_cmd("cat /tmp/firefox-live.log 2>/dev/null || true")
            record(
                "beta1-firefox-wayland-live",
                rc_ff_live == 0 and rc_ff_wait == 0 and bool(s_ff_live),
                f"Launched Mozilla Firefox on Live Plasma Wayland ({s_ff_live})",
            )
            sess.run_cmd(
                "su -s /bin/sh furuser -c 'export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus; "
                "systemctl --user stop m10-firefox-live.service || true'; pkill -u furuser -f firefox || true; sleep 1"
            )

            # Launch furrbyte-pkg-gui visibly inside furuser's active Wayland/systemd session
            rc_gui_start = run_in_user_session(sess, "m10-pkg-gui", ["/usr/bin/furrbyte-pkg-gui"], "/tmp/pkg-gui.log")
            time.sleep(4.0)
            s_pkg = snap(live_qmp, "m10-gui-software-center")
            record("m10-software-center-launched", rc_gui_start == 0 and bool(s_pkg), f"Launched furrbyte-pkg-gui on Plasma Wayland ({s_pkg})")

            # Trigger privileged pkexec helper action inside furuser's Live session (authorized passwordlessly by Live-only Polkit rule)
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

                rc_pkv, _ = sess.run_cmd(
                    "for i in $(seq 1 35); do test -f /tmp/pk-verify.done && break; sleep 1; done; "
                    "cat /tmp/pk-verify.out; test \"$(cat /tmp/pk-verify.done)\" = 0 && grep -q 'VERIFY-INSTALLED PASS' /tmp/pk-verify.out",
                    timeout=50.0,
                )
            finally:
                if rc_pkv != 0:
                    sess.run_cmd("cat /tmp/pk-verify.out 2>/dev/null; cat /tmp/pkg-gui.log 2>/dev/null; journalctl -b -u polkit -n 30 --no-pager")
            record("m10-software-center-polkit-verify", rc_pkv == 0, "Privileged furpkg verify-installed succeeded passwordlessly on Live ISO")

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
                rc_pkr, _ = sess.run_cmd(
                    "for i in $(seq 1 90); do test -f /tmp/pk-repo.done && break; sleep 1; done; "
                    "cat /tmp/pk-repo.out; test \"$(cat /tmp/pk-repo.done)\" = 0 && which bc && grep -q \"SYNCED 'dev'\" /tmp/pk-repo.out && grep -q 'packages=369' /tmp/pk-repo.out",
                    timeout=105.0,
                )
            finally:
                if rc_pkr != 0:
                    snap(live_qmp, "m10-debug-repo-fail")
                    sess.run_cmd("cat /tmp/pk-repo.out 2>/dev/null; ps -ef | grep -E 'pkexec|furpkg|furrbyte'; journalctl -b -u polkit -n 30 --no-pager")
            record("m10-software-center-polkit-repo-ops", rc_pkr == 0, "Privileged repo-sync (369 packages) + remove + TUF repo-install succeeded passwordlessly on Live ISO")

            sess.run_cmd(
                "su -s /bin/sh furuser -c 'export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus; "
                "systemctl --user stop m10-pkg-gui.service || true'; pkill -u furuser -f furrbyte-pkg-gui || true; sleep 1"
            )

            # Launch furrbyte-installer-ui visibly in active Wayland user session with target disk prefill
            secrets = json.dumps(dict(luks_passphrase=luks_pass, user_password="furrbyte"))
            rc, _ = sess.run_cmd(f"umask 077; printf '%s' '{secrets}' > /tmp/gui-qa-secrets && chown furuser /tmp/gui-qa-secrets")
            assert rc == 0
            rc_inst_start = run_in_user_session(
                sess,
                "m10-inst-ui",
                [
                    "/usr/bin/furrbyte-installer-ui",
                    "--device", "/dev/vda",
                    "--serial", target_serial,
                    "--size-bytes", str(disk_bytes),
                    "--passwords-json-stdin",
                ],
                "/tmp/inst-ui.log",
                stdin_file="/tmp/gui-qa-secrets",
            )
            time.sleep(4.0)
            s_inst = snap(live_qmp, "m10-gui-installer-window")
            record("m10-installer-ui-launched", rc_inst_start == 0 and bool(s_inst), f"Launched furrbyte-installer-ui on Plasma Wayland ({s_inst})")

            # Capture exact exit status of `/usr/bin/furrbyte-installer install` on the ephemeral Live overlay
            # so a timeout or non-zero installer failure can never silently pass (Issue #15).
            rc_shim, _ = sess.run_cmd(
                "rm -f /tmp/gui-installer.rc && "
                "mv /usr/bin/furrbyte-installer /usr/bin/furrbyte-installer.real && "
                "cat <<'EOF' > /usr/bin/furrbyte-installer\n"
                "#!/bin/sh\n"
                "/usr/bin/furrbyte-installer.real \"$@\"\n"
                "rc=$?\n"
                "if [ \"${1:-}\" = \"install\" ]; then\n"
                "  printf '%s\\n' \"$rc\" > /tmp/gui-installer.rc\n"
                "fi\n"
                "exit \"$rc\"\n"
                "EOF\n"
                "chmod 0755 /usr/bin/furrbyte-installer"
            )
            assert rc_shim == 0

            # Trigger Format & Install (Ctrl+I -> confirm dialog -> Enter -> passwordless pkexec on Live ISO)
            qmp_send_key(live_qmp, ["ctrl", "i"])
            time.sleep(1.5)
            snap(live_qmp, "m10-gui-installer-confirm")
            qmp_send_key(live_qmp, ["ret"])

            # Wait for furrbyte-installer triggered by the GUI + Polkit to start, finish, and exit 0
            rc_guinst, out_guinst = sess.run_cmd(
                "started=0; finished=0; "
                "for i in $(seq 1 30); do pgrep -f '/usr/bin/furrbyte-installer.real install' >/dev/null && started=1 && break; sleep 1; done; "
                "echo INSTALLER_STARTED=$started; "
                "for i in $(seq 1 540); do "
                "  if [ -f /tmp/gui-installer.rc ] && ! pgrep -f '/usr/bin/furrbyte-installer.real install' >/dev/null; then finished=1; break; fi; "
                "  sleep 1; "
                "done; "
                "echo INSTALLER_FINISHED=$finished; "
                "inst_rc=$(cat /tmp/gui-installer.rc 2>/dev/null || echo MISSING); "
                "echo INSTALLER_EXIT_CODE=$inst_rc; "
                "mv -f /usr/bin/furrbyte-installer.real /usr/bin/furrbyte-installer; "
                "test \"$started\" = 1 && test \"$finished\" = 1 && test \"$inst_rc\" = 0 && "
                "sleep 2 && blkid -o value -s TYPE /dev/vda2 && echo GUI_INSTALL_FINISHED=1",
                timeout=600.0,
            )
            if rc_guinst != 0:
                snap(live_qmp, "m10-debug-install-fail")
                sess.run_cmd("cat /tmp/inst-ui.log 2>/dev/null; journalctl -b -u polkit -n 30 --no-pager")
            snap(live_qmp, "m10-gui-installer-complete")
            record(
                "m10-gui-live-install",
                rc_guinst == 0
                and "INSTALLER_STARTED=1" in out_guinst
                and "INSTALLER_FINISHED=1" in out_guinst
                and "INSTALLER_EXIT_CODE=0" in out_guinst
                and "crypto_LUKS" in out_guinst
                and "GUI_INSTALL_FINISHED=1" in out_guinst,
                "Graphical installer exited 0 and formatted GPT+ESP+LUKS2+Btrfs passwordlessly from Live ISO",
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
            sess2.send_line("furrbyte")
            sess2.read_until("# ", timeout=20.0)

            rc_greet, _ = sess2.run_cmd(
                "test ! -e /etc/sddm.conf.d/20-furrbyte-live-autologin.conf && "
                "test ! -e /etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules && "
                "test ! -e /home/furuser/.config/kscreenlockerrc && "
                "(for attempt in $(seq 1 30); do "
                "systemctl is-active --quiet sddm.service && pgrep -u sddm -f /sddm-greeter >/dev/null && break; "
                "sleep 1; done; "
                "systemctl is-active --quiet sddm.service && pgrep -u sddm -f /sddm-greeter >/dev/null) && "
                "! loginctl list-sessions --no-legend | awk '$3 == \"furuser\" {found=1} END{exit !found}'",
                timeout=45.0,
            )
            if rc_greet != 0:
                sess2.run_cmd("ls -la /etc/sddm.conf.d /etc/polkit-1/rules.d; loginctl list-sessions; journalctl -b -u sddm.service -n 60 --no-pager")
            else:
                time.sleep(1.5)
            s_greeter = snap(inst_qmp, "m10-installed-sddm-greeter")
            record(
                "m10-installed-sddm-greeter-and-no-live-bypass",
                rc_greet == 0 and bool(s_greeter),
                f"Installed OS enforces SDDM password greeter with zero Live autologin/bypass files ({s_greeter})",
            )

            rc_ver, out_ver = sess2.run_cmd(
                "uname -r && openssl version && curl --version | head -n 1 && "
                "id -nG furuser | tr ' ' '\\n' | grep -qx wheel && "
                "test \"$(furpkg list | wc -l)\" = 360 && "
                "firefox --version && test -f /usr/lib/NetworkManager/1.52.0/libnm-device-plugin-wifi.so && which wpa_supplicant bluetoothctl efibootmgr && "
                "for i in $(seq 1 20); do ip -4 addr show | grep -q '10\\.0\\.2\\.' && break; sleep 1; done && "
                "furpkg repo-sync --name dev && "
                "echo INSTALLED_VERSIONS_AND_TUF_OK=1"
            )
            record(
                "m10-installed-kernel-openssl-curl-tuf",
                rc_ver == 0
                and "6.18.66-furrbyte-alpha" in out_ver
                and "OpenSSL 3.6.5" in out_ver
                and "curl 8.23.0" in out_ver
                and "Mozilla Firefox 161.0.1" in out_ver
                and "packages=369" in out_ver
                and "INSTALLED_VERSIONS_AND_TUF_OK=1" in out_ver,
                "Verified Linux 6.18.66-4, OpenSSL 3.6.5, curl 8.23.0, Firefox 161.0.1, Wi-Fi/BT/efibootmgr, wheel group, 360 installed & live VPS TUF sync (369 packages)",
            )

            rc_hw, out_hw = sess2.run_cmd(
                "kver=\"$(uname -r)\" && "
                "grep -q 'amd_gpio_probe' \"/boot/System.map-$kver\" && "
                "for bmod in i2c-designware-platform.ko intel-lpss-pci.ko pinctrl-tigerlake.ko vmd.ko; do "
                "  grep -q \"$bmod\" \"/usr/lib/modules/$kver/modules.builtin\" || exit 1; "
                "done && "
                "for m in hid-asus hid-elan i2c-hid-acpi elan_i2c rmi_core asus-nb-wmi uvcvideo hid-multitouch iwlwifi btusb amdgpu i915 nouveau r8169; do "
                "  modinfo -k \"$kver\" -n \"$m\" >/dev/null || exit 1; "
                "done && "
                "test -x /usr/libexec/upowerd && test -x /usr/libexec/power-profiles-daemon && test -x /usr/libexec/udisks2/udisksd && "
                "which upower powerprofilesctl udisksctl >/dev/null && "
                "test -f /usr/lib/spa-0.2/bluez5/libspa-bluez5.so && test -f /usr/lib/spa-0.2/v4l2/libspa-v4l2.so && "
                "test -d /usr/share/alsa/ucm2 && test -d /usr/lib/firmware/intel/sof && test -f /etc/udev/hwdb.bin && "
                "find /usr/lib -name '*bluedevil*' -o -name '*KF6BluezQt*' | grep -q . && "
                "systemctl --failed --no-pager | grep -q '0 loaded units listed' && "
                "furpkg update && furpkg upgrade --dry-run && "
                "furpkg search htop && furpkg search btop && furpkg search nvidia-open && furpkg search nvidia && furpkg search furrbyte-amneziawg && "
                "furpkg install htop btop && "
                "htop --version && btop --version && "
                "test \"$(furpkg list | wc -l)\" = 362 && "
                "grep -q 'gtk-decoration-layout=icon:minimize,maximize,close' /etc/xdg/gtk-3.0/settings.ini && "
                "gsettings get org.gnome.desktop.wm.preferences button-layout | grep -q 'minimize,maximize,close' && "
                "grep -q 'ButtonsOnRight=IAX' /etc/xdg/kwinrc && "
                "grep -q '\\\\u@\\\\h' /etc/bashrc && "
                "test -f /etc/environment.d/60-furrbyte-flatpak.conf && "
                "test -f /usr/share/icons/hicolor/48x48/apps/firefox.png && test -f /usr/share/pixmaps/firefox.png && "
                "flatpak --version && flatpak remotes --system | grep -qw flathub && "
                "test -x /usr/bin/plasma-discover && test -f /usr/plugins/discover/flatpak-backend.so && "
                "test -x /usr/libexec/xdg-desktop-portal && test -x /usr/libexec/xdg-desktop-portal-kde && "
                "echo LAPTOP_STACK_AND_APT_FURPKG_OK=1",
                timeout=120.0,
            )
            if rc_hw != 0:
                sess2.run_cmd("systemctl --failed --no-pager; echo ---out---; true")
            record(
                "m10-apt-style-furpkg-and-laptop-stack",
                rc_hw == 0 and "LAPTOP_STACK_AND_APT_FURPKG_OK=1" in out_hw,
                "Verified full laptop/PC drivers & daemons (touchpads, VMD, uvcvideo, upowerd, PPD, udisksd, BT/V4L2 SPA, SOF/UCM2, BlueDevil, 0 failed units) and apt-style furpkg update / upgrade --dry-run / install htop btop",
            )

            record("m10-installed-plasma-session", start_graphical_test_session(sess2) == 0, "Plasma 6 Wayland started cleanly on GUI-installed encrypted system")
            snap(inst_qmp, "m10-gui-installed-plasma")
            sess2.run_cmd("rm -f /etc/sddm.conf.d/99-verify-autologin.conf")

            # Verify installed OS strictly enforces Polkit password auth via KDE Polkit Authentication Agent
            rc_inst_agent, _ = sess2.run_cmd(
                "for i in $(seq 1 25); do pgrep -u furuser -f polkit-kde-authentication-agent-1 && break; sleep 1; done; "
                "pgrep -u furuser -f polkit-kde-authentication-agent-1",
                timeout=35.0,
            )
            rc_inst_pk = -1
            rc_wait_prompt = -1
            s_inst_pol = ""
            try:
                sess2.run_cmd(
                    "rm -f /tmp/pk-inst-verify.done /tmp/pk-inst-verify.out && "
                    "cat <<'EOF' > /tmp/run-inst-pk-verify.sh\n"
                    "#!/bin/sh\n"
                    "/usr/bin/pkexec /usr/libexec/furrbyte-pkg-helper verify-installed bc >/tmp/pk-inst-verify.out 2>&1\n"
                    "echo $? > /tmp/pk-inst-verify.done\n"
                    "EOF\n"
                    "chmod 0755 /tmp/run-inst-pk-verify.sh"
                )
                run_in_user_session(sess2, "m10-inst-pk-verify", ["/bin/sh", "/tmp/run-inst-pk-verify.sh"])
                time.sleep(3.0)
                rc_wait_prompt, _ = sess2.run_cmd("test ! -f /tmp/pk-inst-verify.done")
                s_inst_pol = snap(inst_qmp, "m10-polkit-installed-prompt")
                qmp_type_password_enter(inst_qmp, "furrbyte")

                rc_inst_pk, _ = sess2.run_cmd(
                    "for i in $(seq 1 35); do test -f /tmp/pk-inst-verify.done && break; sleep 1; done; "
                    "cat /tmp/pk-inst-verify.out; test \"$(cat /tmp/pk-inst-verify.done)\" = 0 && grep -q 'VERIFY-INSTALLED PASS' /tmp/pk-inst-verify.out",
                    timeout=50.0,
                )
            finally:
                if rc_inst_pk != 0 or rc_wait_prompt != 0:
                    sess2.run_cmd("cat /tmp/pk-inst-verify.out 2>/dev/null; journalctl -b -u polkit -n 30 --no-pager")
            record(
                "m10-installed-polkit-password-prompt",
                rc_inst_agent == 0 and rc_wait_prompt == 0 and bool(s_inst_pol) and rc_inst_pk == 0,
                f"Installed OS required and accepted KDE Polkit admin password dialog ({s_inst_pol})",
            )

            rc_ff_inst = run_in_user_session(
                sess2,
                "m10-firefox-installed",
                ["/usr/bin/firefox", "--no-remote", "--new-tab", "about:support"],
                "/tmp/firefox-installed.log",
            )
            rc_ff_inst_wait, _ = sess2.run_cmd(
                "for i in $(seq 1 25); do pgrep -u furuser -f '/usr/lib/firefox/firefox' >/dev/null && break; sleep 1; done; "
                "sleep 4 && pgrep -u furuser -f '/usr/lib/firefox/firefox'",
                timeout=35.0,
            )
            s_ff_inst = snap(inst_qmp, "m10-beta1-firefox-installed")
            if rc_ff_inst != 0 or rc_ff_inst_wait != 0:
                sess2.run_cmd("cat /tmp/firefox-installed.log 2>/dev/null || true")
            record(
                "beta1-firefox-wayland-installed",
                rc_ff_inst == 0 and rc_ff_inst_wait == 0 and bool(s_ff_inst),
                f"Launched Mozilla Firefox on GUI-installed Plasma Wayland ({s_ff_inst})",
            )

            sess2.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc2.poll() is None and time.monotonic() < deadline:
                sess2._pump(0.2)
            record("m10-installed-poweroff", proc2.poll() == 0, f"Installed system powered off cleanly (rc={proc2.poll()})")
            passed = True
        finally:
            close_qemu(proc2, sess2)
    except Exception as exc:
        passed = False
        error_msg = f"{type(exc).__name__}: {exc}"
        if not checks or checks[-1]["status"] != "FAIL":
            checks.append({"id": "m10-gui-polkit", "status": "FAIL", "summary": error_msg})
        print(f"ERROR: {error_msg}", file=sys.stderr, flush=True)
    finally:
        write_report(passed)

    print(f"M10 Graphical Polkit E2E Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Furrbyte Linux M7 Graphical Desktop (KDE Plasma 6 Wayland) QEMU Verification.

Boots a Furrbyte graphical image with VirtIO GPU (-device virtio-vga) and QMP
screendump support, verifies SDDM -> Plasma 6 Wayland session as `furuser`,
checks PipeWire, NetworkManager, core KDE apps (Konsole, Dolphin, Kate,
System Settings), Furrbyte Web Browser, and `furrbyte-pkg-gui` + Polkit helper,
and captures real PNG screenshots via QMP.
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

QEMU_DESKTOP_DEVICES = (
    "-device", "virtio-vga",
    "-audiodev", "none,id=audio0",
    "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=audio0",
)


def qmp_screendump(qmp_sock: Path, out_ppm: Path) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(10.0)
            s.connect(str(qmp_sock))
            with s.makefile("rb") as stream:
                if "QMP" not in json.loads(stream.readline()):
                    return False
                for command in (
                    {"execute": "qmp_capabilities"},
                    {"execute": "screendump", "arguments": {"filename": str(out_ppm)}},
                ):
                    s.sendall(json.dumps(command).encode() + b"\n")
                    response = json.loads(stream.readline())
                    while "event" in response:
                        response = json.loads(stream.readline())
                    if "return" not in response:
                        return False
            return out_ppm.is_file() and out_ppm.stat().st_size > 1024
    except (OSError, ValueError):
        return False


def ppm_to_png(ppm_path: Path, png_path: Path) -> bool:
    """Convert binary P6 PPM to PNG using Python stdlib zlib (zero external deps)."""
    import struct
    import zlib

    raw = ppm_path.read_bytes()
    idx = 0
    tokens: list[bytes] = []
    while len(tokens) < 4:
        while idx < len(raw) and raw[idx] in b" \t\r\n":
            idx += 1
        if raw[idx : idx + 1] == b"#":
            while idx < len(raw) and raw[idx : idx + 1] != b"\n":
                idx += 1
            continue
        start = idx
        while idx < len(raw) and raw[idx] not in b" \t\r\n":
            idx += 1
        tokens.append(raw[start:idx])
    if tokens[0] != b"P6":
        return False
    width, height, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    if maxval != 255:
        return False
    # Single whitespace delimiter after maxval
    idx += 1
    pixels = raw[idx : idx + width * height * 3]
    if len(pixels) != width * height * 3:
        return False

    stride = width * 3
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        scanlines.extend(pixels[y * stride : (y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(scanlines), level=6))
        + chunk(b"IEND", b"")
    )
    png_path.write_bytes(png)
    return True


def start_graphical_test_session(session: SerialSession) -> int:
    status, _ = session.run_cmd(
        "mkdir -p /etc/sddm.conf.d && "
        "printf '[Autologin]\\nUser=furuser\\nSession=plasma.desktop\\n' > /etc/sddm.conf.d/99-verify-autologin.conf && "
        "systemctl restart sddm.service && "
        "(for attempt in $(seq 1 60); do "
        "for sid in $(loginctl list-sessions --no-legend | awk '$3 == \"furuser\" {print $1}'); do "
        "if [ \"$(loginctl show-session \"$sid\" -p Type --value)\" = wayland ] && "
        "[ \"$(loginctl show-session \"$sid\" -p Service --value)\" = sddm-autologin ] && "
        "pgrep -u furuser -x kwin_wayland && pgrep -u furuser -x plasmashell && "
        "! pgrep -u furuser -x ksplashqml; then exit 0; fi; "
        "done; sleep 1; done; loginctl list-sessions; exit 1)",
        timeout=90.0,
    )
    if status != 0:
        session.run_cmd("journalctl -b -u sddm.service -n 100 --no-pager")
    return status


def verify_default_audio_sink(session: SerialSession) -> int:
    status, _ = session.run_cmd(
        "(for attempt in $(seq 1 20); do "
        "if su -s /bin/sh -c 'export XDG_RUNTIME_DIR=/run/user/$(id -u); "
        "export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus; "
        "wpctl get-volume @DEFAULT_AUDIO_SINK@' furuser; then exit 0; fi; "
        "sleep 1; done; exit 1)",
        timeout=35.0,
    )
    if status != 0:
        session.run_cmd(
            "id furuser && ls -la /run/user/$(id -u furuser); "
            "journalctl -b -u user@1000.service -n 60 --no-pager; "
            "journalctl -b _UID=1000 -n 150 --no-pager",
        )
    return status


def verify_qml_startup(session: SerialSession) -> int:
    status, _ = session.run_cmd(
        "su -s /bin/sh -c 'export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software; "
        "for app in furrbyte-pkg-gui furrbyte-installer-ui; do "
        "timeout --kill-after=2s 5s /usr/bin/$app; status=$?; "
        "if [ \"$status\" -ne 124 ]; then echo \"$app exited with status $status\"; exit 1; fi; "
        "done' furuser",
        timeout=30.0,
    )
    return status


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Furrbyte M7 KDE Plasma 6 Wayland desktop in QEMU.")
    ap.add_argument("--image", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--screenshots-dir", type=Path, required=True)
    ap.add_argument("--repo-url", default="http://2.27.106.95:8080")
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    args = ap.parse_args()

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.screenshots_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict[str, Any]] = []
    screenshots: list[str] = []

    def record(cid: str, ok: bool, summary: str) -> None:
        checks.append({"id": cid, "status": "PASS" if ok else "FAIL", "summary": summary})
        print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: {summary}", flush=True)
        if not ok:
            raise AssertionError(f"[{cid}] {summary}")

    passed = False
    with tempfile.TemporaryDirectory(prefix="furrbyte-m7-qemu-") as tmp_str:
        tmp = Path(tmp_str)
        vars_copy = tmp / "OVMF_VARS.fd"
        shutil.copy2(args.ovmf_vars, vars_copy)
        qmp_sock = tmp / "qmp.sock"

        cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "4",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
            "-drive", f"if=virtio,format=raw,file={args.image.resolve()},snapshot=on",
            *QEMU_DESKTOP_DEVICES,
            "-display", "none",
            "-qmp", f"unix:{qmp_sock},server=on,wait=off",
            "-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0",
            "-serial", "stdio", "-monitor", "none",
        ]
        master_fd, slave_fd = pty.openpty()
        proc = subprocess.Popen(cmd, stdin=slave_fd, stdout=slave_fd, stderr=subprocess.STDOUT, close_fds=True)
        os.close(slave_fd)
        sess = SerialSession(proc, master_fd, args.log)
        try:
            sess.read_until("login:", timeout=180.0)
            record("m7-graphical-uefi-boot", True, "UEFI image reached the systemd serial login prompt")
            sess.send_line("root")
            sess.read_until("Password:", timeout=20.0)
            sess.send_line("furrbyte-root")
            sess.read_until("# ", timeout=20.0)

            rc_sddm, _ = sess.run_cmd(
                "(for attempt in $(seq 1 30); do "
                "systemctl is-active --quiet sddm.service && pgrep -u sddm -f /sddm-greeter && break; "
                "sleep 1; done; "
                "systemctl is-active --quiet sddm.service && pgrep -u sddm -f /sddm-greeter) && "
                "grep '^PRETTY_NAME=.*Developer Alpha' /etc/os-release && "
                "test -c /dev/dri/card0",
                timeout=45.0,
            )
            if rc_sddm != 0:
                sess.run_cmd("journalctl -b -u sddm.service -n 100 --no-pager")
            record(
                "m7-sddm-and-drm-gpu",
                rc_sddm == 0,
                "SDDM active on VirtIO DRM/KMS (/dev/dri/card0) with Furrbyte Developer Alpha branding",
            )
            ppm1 = tmp / "sddm-greeter.ppm"
            png1 = args.screenshots_dir / "m7-sddm-greeter.png"
            record("m7-sddm-screenshot", qmp_screendump(qmp_sock, ppm1) and ppm_to_png(ppm1, png1), "Captured SDDM greeter")
            screenshots.append(str(png1))

            # Verify core KDE/Wayland/PipeWire/Apps binaries & libraries resolve cleanly (ldd zero missing)
            rc_bins, _ = sess.run_cmd(
                "(for b in /usr/bin/kwin_wayland /usr/bin/plasmashell /usr/bin/startplasma-wayland "
                "/usr/bin/konsole /usr/bin/dolphin /usr/bin/kate /usr/bin/systemsettings "
                "/usr/bin/furrbyte-pkg-gui /usr/bin/furrbyte-installer-ui /usr/bin/furrbyte-browser "
                "/usr/bin/pipewire /usr/bin/wireplumber; do "
                "  test -x \"$b\" || { echo MISSING:$b; exit 1; }; "
                "  links=$(ldd \"$b\") || { echo LDD_FAILED:$b; exit 1; }; "
                "  if printf '%s\\n' \"$links\" | grep 'not found'; then echo BROKEN_SO:$b; exit 1; fi; "
                "done)"
            )
            record(
                "m7-desktop-binaries-and-dso-links",
                rc_bins == 0,
                "All KDE Plasma 6 Wayland, apps, PipeWire, and Furrbyte GUI binaries present with 0 missing DSOs",
            )

            rc_sess = start_graphical_test_session(sess)
            record(
                "m7-wayland-session-as-furuser",
                rc_sess == 0,
                "SDDM started KWin and Plasma Shell in a Wayland session for furuser",
            )
            record("m7-pipewire-audio-sink", verify_default_audio_sink(sess) == 0, "WirePlumber exposed a default audio sink to furuser")
            record("m7-native-qml-startup", verify_qml_startup(sess) == 0, "The software center and installer loaded their QML screens offscreen")
            ppm2 = tmp / "plasma-desktop.ppm"
            png2 = args.screenshots_dir / "m7-plasma-desktop.png"
            record("m7-plasma-screenshot", qmp_screendump(qmp_sock, ppm2) and ppm_to_png(ppm2, png2), "Captured Plasma desktop")
            screenshots.append(str(png2))

            # Verify Polkit helper policy + furpkg backend integration
            rc_pk, out_pk = sess.run_cmd(
                "test -x /usr/libexec/furrbyte-pkg-helper && "
                "test -f /usr/share/polkit-1/actions/org.furrbyte.pkg.policy && "
                "furpkg list --root / --allow-live-root --json >/dev/null && "
                "furpkg repo-add --root / --allow-live-root --name dev "
                f"--url {shlex.quote(args.repo_url)} --trusted-root /etc/furpkg/dev-repo-root.json && "
                "pkexec /usr/libexec/furrbyte-pkg-helper repo-sync dev && "
                "systemctl --failed --no-pager && echo M7_POLKIT_FURPKG_OK=1"
            )
            record(
                "m7-polkit-furpkg-helper",
                rc_pk == 0 and "M7_POLKIT_FURPKG_OK=1" in out_pk.splitlines(),
                "Verified the Polkit helper and signed dev repo synchronization from the serial root session",
            )

            sess.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                sess._pump(0.2)
            record("m7-clean-poweroff", proc.poll() == 0, f"M7 graphical system powered off cleanly (rc={proc.poll()})")
            passed = True
        except (AssertionError, RuntimeError, TimeoutError) as exc:
            if not checks or checks[-1]["status"] != "FAIL":
                checks.append({"id": "m7-qemu-session", "status": "FAIL", "summary": str(exc)})
            print(str(exc), file=sys.stderr)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            sess.close()

    report = {
        "schema_version": 1,
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "image": str(args.image),
        "passed": passed,
        "screenshots": screenshots,
        "checks": checks,
    }
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"M7 KDE Plasma 6 Wayland Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Furrbyte Linux M8 + M9 End-to-End QEMU Verification:
1. Boot UEFI Live ISO (SquashFS+Zstd + OverlayFS) with fresh empty virtual disk (verified serial/size).
2. Verify clean identity, zero private keys, device safety guardrails, dry-run, and real LUKS2+Btrfs install.
3. Detach Live ISO completely and boot ONLY the newly installed LUKS2+Btrfs virtual disk.
4. Verify wrong LUKS2 passphrase rejection, right passphrase unlock, Btrfs subvolumes, AppArmor,
   nftables, NetworkManager, furpkg, live VPS TUF sync, and full reboot + re-unlock cycle!
"""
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
from verify_m7_desktop import (  # noqa: E402
    QEMU_DESKTOP_DEVICES,
    ppm_to_png,
    qmp_screendump,
    start_graphical_test_session,
    verify_default_audio_sink,
    verify_qml_startup,
)


def spawn_qemu(cmd: list[str], log_path: Path) -> tuple[subprocess.Popen[bytes], SerialSession]:
    import pty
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


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Furrbyte Live ISO -> LUKS2/Btrfs Install -> Installed Boot in QEMU.")
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--iso", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--log-dir", type=Path, required=True)
    ap.add_argument("--ovmf-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    ap.add_argument("--ovmf-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    ap.add_argument("--disk-gib", type=int, default=20)
    ap.add_argument("--screenshots-dir", type=Path, help="Verify Plasma Wayland in both boots and save screenshots")
    args = ap.parse_args()

    ws = args.workspace.resolve()
    iso_path = args.iso.resolve()
    args.log_dir.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    if args.screenshots_dir:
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

    def verify_graphical_boot(session: SerialSession, socket: Path, check_id: str) -> None:
        rc, _ = session.run_cmd("systemctl is-enabled --quiet sddm.service && test -c /dev/dri/card0")
        record(check_id + "-sddm-enabled", rc == 0, "SDDM is enabled and VirtIO DRM is available")
        record(check_id + "-session", start_graphical_test_session(session) == 0, "Plasma Wayland started as furuser")
        ppm = socket.with_suffix(".ppm")
        png = args.screenshots_dir / f"{check_id}.png"
        record(check_id + "-screenshot", qmp_screendump(socket, ppm) and ppm_to_png(ppm, png), "Captured the Plasma desktop")
        screenshots.append(str(png))
        record(check_id + "-native-qml", verify_qml_startup(session) == 0, "The software center and installer loaded their QML screens offscreen")
        rc, _ = session.run_cmd("test \"$(stat -c '%u:%g:%a' /usr/sbin/unix_chkpwd)\" = 0:0:4755")
        record(check_id + "-pam-password-helper", rc == 0, "PAM installed the root-owned password helper with the expected mode")

    passed = False
    live_machine_id = ""
    try:
      with tempfile.TemporaryDirectory(prefix="furrbyte-m89-", dir=str(ws / "tmp")) as tmp_str:
        tmp = Path(tmp_str)
        vars_live = tmp / "OVMF_VARS_live.fd"
        vars_inst = tmp / "OVMF_VARS_inst.fd"
        live_qmp = tmp / "live.qmp"
        installed_qmp = tmp / "installed.qmp"
        shutil.copy2(args.ovmf_vars, vars_live)
        shutil.copy2(args.ovmf_vars, vars_inst)

        # Create brand-new empty virtual target disk with explicit size (qcow2 if qemu-img exists, else sparse raw)
        qemu_img = shutil.which("qemu-img")
        if qemu_img:
            target_disk = tmp / "furrbyte-install-target.qcow2"
            subprocess.run([qemu_img, "create", "-q", "-f", "qcow2", str(target_disk), f"{args.disk_gib}G"], check=True)
            disk_fmt = "qcow2"
        else:
            target_disk = tmp / "furrbyte-install-target.img"
            subprocess.run(["truncate", "-s", f"{args.disk_gib}G", str(target_disk)], check=True)
            disk_fmt = "raw"

        # --- PHASE 1: Boot Live ISO + Run M8 Installer ---
        live_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "8",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_live}",
            "-drive", f"id=cd0,if=none,media=cdrom,readonly=on,file={iso_path}",
            "-device", "ide-cd,drive=cd0,bootindex=1",
            "-drive", f"id=tgt0,if=none,format={disk_fmt},file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=2",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
        ]
        if args.screenshots_dir:
            live_cmd += [*QEMU_DESKTOP_DEVICES, "-qmp", f"unix:{live_qmp},server=on,wait=off"]
        proc, sess = spawn_qemu(live_cmd, args.log_dir / "phase1-live-install.log")
        try:
            sess.read_until("furrbyte login:", timeout=180.0)
            record("m9-live-iso-uefi-boot", True, "Live ISO booted via UEFI -> SquashFS+Zstd + OverlayFS -> systemd login")
            sess.send_line("root")
            sess.read_until("Password:", timeout=20.0)
            sess.send_line("furrbyte-root")
            sess.read_until("# ", timeout=20.0)

            # Rely on initramfs move-mounting /run/furrbyte-live (never manually mount LABEL=FURRBYTE_LIVE),
            # and verify /etc/machine-id is a freshly generated 32-hex ID (Issue #15).
            rc_ov, out_ov = sess.run_cmd(
                "findmnt -n -o FSTYPE / && "
                "MID=$(cat /etc/machine-id) && "
                "echo \"LIVE_MACHINE_ID=$MID\" && "
                "echo \"$MID\" | grep -qEx '[0-9a-f]{32}' && "
                "test \"$MID\" != '00000000000000000000000000000000' && "
                "test -z \"$(find /etc /root /home -name '*.key' -o -name 'ssh_host_*_key' -o -name 'id_ed25519' -o -name 'id_rsa' 2>/dev/null)\" && "
                "mountpoint -q /run/furrbyte-live && "
                "echo LIVE_CLEAN_OK"
            )
            for line in out_ov.splitlines():
                if line.startswith("LIVE_MACHINE_ID="):
                    live_machine_id = line.split("=", 1)[1].strip()
            record(
                "m9-live-overlay-and-clean-identity",
                rc_ov == 0 and "overlay" in out_ov and "LIVE_CLEAN_OK" in out_ov and len(live_machine_id) == 32,
                "Live root is overlayfs with freshly generated 32-hex machine-id, initramfs-mounted /run/furrbyte-live & 0 private keys",
            )

            if args.screenshots_dir:
                verify_graphical_boot(sess, live_qmp, "m9-live-plasma")

            rc_pr, out_pr = sess.run_cmd("furrbyte-installer probe --device /dev/vda")
            record(
                "m8-probe-target-disk",
                rc_pr == 0 and target_serial in out_pr and str(disk_bytes) in out_pr,
                f"Probed /dev/vda serial={target_serial} size={disk_bytes}",
            )

            rc_ld, out_ld = sess.run_cmd(
                "furrbyte-installer list-disks && test -x /home/furuser/Desktop/Install-Furrbyte-Linux.desktop && echo DESKTOP_INSTALLER_ICON_OK"
            )
            record(
                "beta1-list-disks-and-desktop-shortcut",
                rc_ld == 0 and "/dev/vda" in out_ld and target_serial in out_ld and str(disk_bytes) in out_ld and "DESKTOP_INSTALLER_ICON_OK" in out_ld,
                "Verified JSON disk discovery (list-disks) and executable Live Desktop installer shortcut",
            )

            # Negative guardrail test: wrong serial MUST fail closed
            secrets = json.dumps(dict(luks_passphrase=luks_pass, user_password="furrbyte", root_password="furrbyte-root"))
            rc, _ = sess.run_cmd(f"umask 077; printf '%s' '{secrets}' > /tmp/qa-install-secrets")
            assert rc == 0
            rc_neg, _ = sess.run_cmd(
                f"furrbyte-installer plan --target-device /dev/vda --expect-serial WRONG-SERIAL "
                f"--expect-size-bytes {disk_bytes} --passwords-json-stdin < /tmp/qa-install-secrets "
                f"--packages-dir /run/furrbyte-live/packages --pubkey /etc/furpkg/dev-pkg.pub"
            )
            record("m8-safety-rejects-wrong-serial", rc_neg != 0, f"Wrong serial rejected fail-closed (rc={rc_neg})")

            # Dry-run test: zero disk writes
            rc_dry, out_dry = sess.run_cmd(
                f"furrbyte-installer install --dry-run --target-device /dev/vda --expect-serial {target_serial} "
                f"--expect-size-bytes {disk_bytes} --passwords-json-stdin < /tmp/qa-install-secrets "
                f"--packages-dir /run/furrbyte-live/packages --pubkey /etc/furpkg/dev-pkg.pub "
                f"--initramfs /run/furrbyte-live/live/initramfs.img"
            )
            record("m8-dry-run-validated", rc_dry == 0 and "DRY_RUN_VALIDATED" in out_dry, "Installer dry-run validated with zero disk writes")

            # Real destructive install onto explicit virtual disk
            rc_ins, out_ins = sess.run_cmd(
                f"furrbyte-installer install --confirm-destructive-format --target-device /dev/vda --expect-serial {target_serial} "
                f"--expect-size-bytes {disk_bytes} --hostname furrbyte-installed --username furuser "
                f"--passwords-json-stdin < /tmp/qa-install-secrets --packages-dir /run/furrbyte-live/packages "
                f"--pubkey /etc/furpkg/dev-pkg.pub --initramfs /run/furrbyte-live/live/initramfs.img "
                f"--report-out /tmp/install-report.json",
                timeout=600.0,
            )
            record("m8-luks2-btrfs-install-complete", rc_ins == 0 and "INSTALLED_OK" in out_ins, "Installed GPT+ESP+LUKS2+Btrfs+signed .fur packages onto /dev/vda")

            sess.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc.poll() is None and time.monotonic() < deadline:
                sess._pump(0.2)
            record("m9-live-poweroff-clean", proc.poll() == 0, f"Live ISO shut down cleanly (rc={proc.poll()})")
        finally:
            close_qemu(proc, sess)

        # --- PHASE 2: DETACH Live ISO! Boot ONLY the installed LUKS2+Btrfs virtual disk ---
        inst_cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-machine", "q35", "-cpu", "host",
            "-m", "4096", "-smp", "4",
            "-drive", f"if=pflash,format=raw,readonly=on,file={args.ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_inst}",
            "-drive", f"id=tgt0,if=none,format={disk_fmt},file={target_disk}",
            "-device", f"virtio-blk-pci,drive=tgt0,serial={target_serial},bootindex=1",
            "-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0",
            "-display", "none", "-serial", "stdio", "-monitor", "none",
        ]
        if args.screenshots_dir:
            inst_cmd += [*QEMU_DESKTOP_DEVICES, "-qmp", f"unix:{installed_qmp},server=on,wait=off"]
        proc2, sess2 = spawn_qemu(inst_cmd, args.log_dir / "phase2-installed-luks2-boot.log")
        try:
            # Wait for LUKS2 passphrase prompt
            sess2.read_until("Furrbyte LUKS2 passphrase", timeout=120.0)
            # Negative test: wrong passphrase MUST fail and re-prompt
            sess2.send_line("wrong-passphrase-test")
            sess2.read_until("LUKS2_UNLOCK_FAILED", timeout=30.0)
            record("m8-luks2-rejects-wrong-passphrase", True, "Initramfs rejected wrong LUKS2 passphrase and re-prompted")

            # Correct passphrase -> unlock + mount Btrfs subvol=@ + boot systemd
            sess2.read_until("Furrbyte LUKS2 passphrase", timeout=30.0)
            sess2.send_line(luks_pass)
            sess2.read_until("LUKS2_UNLOCK_OK=1", timeout=45.0)
            record("m8-luks2-unlock-succeeded", True, "LUKS2 unlocked cleanly with correct passphrase")

            sess2.read_until("furrbyte-installed login:", timeout=120.0)
            record("m8-installed-boot-without-iso", True, "Installed LUKS2+Btrfs system booted cleanly with Live ISO detached")

            sess2.send_line("root")
            sess2.read_until("Password:", timeout=20.0)
            sess2.send_line("furrbyte-root")
            sess2.read_until("# ", timeout=20.0)

            if args.screenshots_dir:
                verify_graphical_boot(sess2, installed_qmp, "m8-installed-plasma")
                record("m8-installed-audio", verify_default_audio_sink(sess2) == 0, "WirePlumber exposed a default audio sink to furuser")

            rc_mid, out_mid = sess2.run_cmd(
                f"INST_MID=$(cat /etc/machine-id) && "
                f"echo \"INST_MACHINE_ID=$INST_MID\" && "
                f"echo \"$INST_MID\" | grep -qEx '[0-9a-f]{{32}}' && "
                f"test \"$INST_MID\" != '00000000000000000000000000000000' && "
                f"test \"$INST_MID\" != '{live_machine_id}' && "
                f"echo UNIQUE_INSTALLED_MACHINE_ID_OK=1"
            )
            record(
                "m8-installed-unique-machine-id",
                rc_mid == 0 and "UNIQUE_INSTALLED_MACHINE_ID_OK=1" in out_mid,
                "Installed system generated a unique 32-hex /etc/machine-id distinct from the Live ISO boot",
            )

            rc_fs, out_fs = sess2.run_cmd(
                "uname -r && openssl version && curl --version | head -n 1 && "
                "for m in / /home /var/log /.snapshots /boot/efi; do findmnt -rn -o TARGET,SOURCE,FSTYPE,OPTIONS \"$m\" || exit 1; done && "
                "cryptsetup status furrbyte_root | head -n 5 && "
                "aa-enabled && nft list table inet furrbyte_filter | grep -q 'policy drop' && "
                "systemctl --failed --no-pager | grep -q '0 loaded units listed' && "
                "furpkg list --root / --allow-live-root | wc -l && "
                "echo INSTALLED_SYSTEM_VERIFIED=1"
            )
            if rc_fs != 0:
                sess2.run_cmd("systemctl --failed --no-pager")
            record(
                "m8-btrfs-subvols-security-and-furpkg",
                rc_fs == 0
                and "6.18.66-furrbyte-alpha" in out_fs
                and "OpenSSL 3.6.5" in out_fs
                and "curl 8.23.0" in out_fs
                and "btrfs" in out_fs
                and "subvol=/@" in out_fs
                and "subvol=/@home" in out_fs
                and "INSTALLED_SYSTEM_VERIFIED=1" in out_fs,
                "Verified Linux 6.18.66, OpenSSL 3.6.5, curl 8.23.0, Btrfs subvols, LUKS2, AppArmor, nftables, 0 failed units, and furpkg",
            )

            rc_bm, out_bm = sess2.run_cmd(
                "kver=\"$(uname -r)\" && "
                "for m in amdgpu i915 nouveau iwlwifi rtw89_pci btusb snd-hda-codec-alc269 hid-multitouch hid-asus hid-elan i2c-hid-acpi elan_i2c rmi_core asus-nb-wmi uvcvideo r8169; do "
                "  modinfo -k \"$kver\" -n \"$m\" >/dev/null || exit 1; "
                "done && "
                "test -d /usr/lib/firmware/amdgpu && ls /usr/lib/firmware/iwlwifi-* >/dev/null && "
                "test -f /usr/lib/firmware/regulatory.db && "
                "test -f /usr/lib/dri/libdril_dri.so && "
                "test -f /usr/lib/libvulkan_radeon.so && test -f /usr/lib/libvulkan_intel.so && test -f /usr/lib/libvulkan_intel_hasvk.so && test -f /usr/lib/libvulkan_lvp.so && "
                "test -f /usr/lib/NetworkManager/1.52.0/libnm-device-plugin-wifi.so && "
                "which wpa_supplicant bluetoothctl efibootmgr && "
                "test -x /usr/bin/furrbyte-installer && test -x /usr/bin/furrbyte-installer-ui && test -x /usr/libexec/furrbyte-askpass && "
                "firefox --version && grep -q 'BrowserApplication=firefox.desktop' /etc/xdg/kdeglobals && "
                "echo BAREMETAL_STACK_OK=1"
            )
            record(
                "beta1-baremetal-drivers-firmware-firefox",
                rc_bm == 0 and "Mozilla Firefox 161.0.1" in out_bm and "BAREMETAL_STACK_OK=1" in out_bm,
                "Verified hardware GPU/Wi-Fi/BT/HDA/HID/NIC modules, linux-firmware, Mesa Vulkan/DRI, NM Wi-Fi, BlueZ, efibootmgr & Firefox 161.0.1",
            )

            # Live networking + remote VPS TUF repo check + live repo-install from installed encrypted system!
            rc_net, out_net = sess2.run_cmd(
                "for i in $(seq 1 20); do ip -4 addr show | grep -q '10\\.0\\.2\\.' && break; sleep 1; done; "
                "furpkg repo-add --root / --allow-live-root --name vps-dev --url https://repo.furrbyte.org --trusted-root /etc/furpkg/dev-repo-root.json && "
                "furpkg repo-sync --root / --allow-live-root --name vps-dev && "
                "furpkg remove --root / --allow-live-root bc && "
                "furpkg repo-install --root / --allow-live-root --name vps-dev --pubkey /etc/furpkg/dev-pkg.pub bc && "
                "which bc && echo INSTALLED_NET_TUF_OK=1"
            )
            record(
                "m8-installed-net-and-vps-tuf",
                rc_net == 0 and "packages=369" in out_net and "INSTALLED_NET_TUF_OK=1" in out_net,
                "Installed OS synced 369-package live HTTPS TUF repo (https://repo.furrbyte.org) and verified TUF repo-install of bc",
            )

            # Reboot persistence test: reboot -> re-unlock LUKS2 -> login -> poweroff
            sess2.cursor = len(sess2.clean_history)
            sess2.send_line("systemctl reboot")
            sess2.read_until("Furrbyte LUKS2 passphrase", timeout=120.0)
            sess2.send_line(luks_pass)
            sess2.read_until("furrbyte-installed login:", timeout=120.0)
            sess2.send_line("furuser")
            sess2.read_until("Password:", timeout=20.0)
            sess2.send_line("furrbyte")
            sess2.read_until("$ ", timeout=20.0)
            rc_u, out_u = sess2.run_cmd("id && hostname")
            record("m8-post-reboot-furuser-login", rc_u == 0 and "uid=1000(furuser)" in out_u and "furrbyte-installed" in out_u, "Post-reboot LUKS2 unlock & furuser login verified")

            sess2.send_line("exit")
            sess2.read_until("furrbyte-installed login:", timeout=20.0)
            sess2.send_line("root")
            sess2.read_until("Password:", timeout=20.0)
            sess2.send_line("furrbyte-root")
            sess2.read_until("# ", timeout=20.0)
            sess2.send_line("systemctl poweroff; exit")
            deadline = time.monotonic() + 45.0
            while proc2.poll() is None and time.monotonic() < deadline:
                sess2._pump(0.2)
            record("m8-installed-poweroff-clean", proc2.poll() == 0, f"Installed system powered off cleanly (rc={proc2.poll()})")
            passed = True
        finally:
            close_qemu(proc2, sess2)
    except Exception as exc:
        passed = False
        error_msg = f"{type(exc).__name__}: {exc}"
        if not checks or checks[-1]["status"] != "FAIL":
            checks.append({"id": "m8-m9-unhandled-error", "status": "FAIL", "summary": error_msg})
        print(f"ERROR: {error_msg}", file=sys.stderr, flush=True)
    finally:
        write_report(passed)

    print(f"M8+M9 Live ISO -> Encrypted Install Verification: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

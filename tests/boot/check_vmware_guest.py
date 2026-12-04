#!/usr/bin/env python3
"""Run as root inside a VMware guest with Plasma or SDDM and an LSI test disk."""
import json
from pathlib import Path
import subprocess


def main() -> None:
    if subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() != "vmware":
        raise SystemExit("Run this check inside the VMware guest.")

    candidates = json.loads(subprocess.check_output(["furrbyte-installer", "list-disks"]))
    disks = {
        disk["path"]: (Path("/sys/class/block") / disk["kernel_name"]).resolve()
        for disk in candidates
    }
    controllers = []
    for pci in Path("/sys/bus/pci/devices").iterdir():
        if (pci / "vendor").read_text().strip() != "0x1000":
            continue
        if (pci / "device").read_text().strip() in {"0x0030", "0x0054"}:
            controllers.append(pci)
    if not controllers:
        raise SystemExit("Attach a virtual disk to LSI Logic Parallel or LSI Logic SAS.")
    for pci in controllers:
        attached = [name for name, path in disks.items() if pci.resolve() in path.parents]
        if not attached:
            raise SystemExit(f"The installer found no disk on {pci.name}.")
        print(f"{pci.name} ({(pci / 'driver').resolve().name}): {', '.join(attached)}")

    pids = subprocess.run(["pgrep", "-x", "kwin_wayland"], capture_output=True, text=True).stdout.split()
    if not pids:
        raise SystemExit("Start the Plasma session or SDDM greeter before checking the cursor.")
    for pid in pids:
        env = (Path("/proc") / pid / "environ").read_bytes().split(b"\0")
        if b"KWIN_FORCE_SW_CURSOR=1" not in env:
            raise SystemExit(f"KWin PID {pid} is missing the VMware cursor setting.")
        print(f"KWin PID {pid} has the software cursor enabled.")


if __name__ == "__main__":
    main()

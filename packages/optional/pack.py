#!/usr/bin/env python3
"""Sign the optional package batch and its installable groups."""

import argparse
import json
from pathlib import Path
import subprocess


PACKAGES = (
    ("jq", "1.8.2", "Command-line JSON processor", "MIT AND BSD-2-Clause", ["glibc"], False),
    ("libusb", "1.0.30", "Userspace USB device access library", "LGPL-2.1-or-later", ["glibc", "systemd"], True),
    ("libevent", "2.1.13", "Event notification library", "BSD-3-Clause", ["glibc", "openssl", "python"], True),
    ("pciutils", "3.15.0", "PCI inspection utilities including lspci", "GPL-2.0-or-later", ["glibc", "kmod", "systemd", "zlib"], False),
    ("usbutils", "020", "USB inspection utilities including lsusb", "GPL-2.0-or-later", ["bash", "glibc", "hwdata", "libusb", "python", "systemd"], False),
    ("tmux", "3.7c", "Terminal multiplexer", "ISC", ["glibc", "libevent", "ncurses"], False),
)

GROUPS = (
    ("furrbyte-cli-tools", "Optional terminal and development utilities", ["htop", "jq", "tmux"]),
    ("furrbyte-hardware-tools", "Optional PCI and USB inspection utilities", ["pciutils", "usbutils"]),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--furpkg", required=True, type=Path)
    parser.add_argument("--sign-key", required=True, type=Path)
    parser.add_argument("--pubkey", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    for name, _, dependencies in GROUPS:
        group = args.stages / name / "usr/share/furrbyte/package-groups"
        group.mkdir(parents=True, exist_ok=True)
        (group / f"{name}.txt").write_text("\n".join(dependencies) + "\n", encoding="utf-8")

    for name, version, desc, license_id, dependencies, library in (
        *PACKAGES, *((name, "1.0", desc, "MIT", deps, False) for name, desc, deps in GROUPS),
    ):
        stage = args.stages / name
        if not stage.is_dir():
            raise FileNotFoundError(stage)
        fields = {
            "schema_version": 1,
            "name": name,
            "version": version,
            "release": 1,
            "architecture": "x86_64",
            "build_epoch": 1700000000,
            "description": desc,
            "license": license_id,
            "dependencies": dependencies,
            "triggers": ["ldconfig"] if library else [],
        }
        metadata = args.output / f"{name}.toml"
        metadata.write_text(
            "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items()), encoding="utf-8"
        )
        archive = args.output / f"{name}-{version}-1-x86_64.fur"
        subprocess.run(
            [args.furpkg, "pack", "--staging", stage, "--metadata", metadata,
             "--output", archive, "--sign-key", args.sign_key], check=True
        )
        subprocess.run([args.furpkg, "verify", "--pubkey", args.pubkey, archive], check=True)


if __name__ == "__main__":
    main()

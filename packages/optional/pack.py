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

SSH_PACKAGES = (
    ("openssh-client", "10.6p2", "OpenSSH client, scp, sftp and key management", "SSH-OpenSSH",
     ["glibc", "openssl", "zlib"], False),
    ("openssh-server", "10.6p2", "OpenSSH server with SFTP and a systemd service", "SSH-OpenSSH",
     ["bash", "furrbyte-branding", "furrbyte-seed-core", "gawk", "glibc", "libxcrypt", "linux-pam",
      "openssh-client >= 10.6p2-1", "openssl", "shadow", "systemd", "util-linux", "zlib"], False),
)

SSH_CONFIGS = {
    "openssh-client": ["etc/ssh/ssh_config"],
    "openssh-server": ["etc/pam.d/sshd", "etc/ssh/moduli", "etc/ssh/sshd_config"],
}

GLVND_MESA = "mesa >= 26.3.1-3"

DESKTOP_PACKAGES = (
    ("libarchive", "3.8.11", "Archive reading and writing library and command-line tools", "BSD-2-Clause",
     ["acl", "attr", "bzip2", "furrbyte-seed-core", "libxml2", "openssl", "xz", "zlib"], True),
    ("libzip", "1.12.1", "ZIP archive library and utilities", "BSD-3-Clause",
     ["bzip2", "furrbyte-seed-core", "openssl", "xz", "zlib"], True),
    ("ark", "26.08.3", "Graphical archive manager with Dolphin integration", "GPL-2.0-or-later",
     ["breeze-icons", "kbookmarks", "kcolorscheme", "kcompletion", "kconfig", "kconfigwidgets", "kcoreaddons",
      "kcrash", "kdbusaddons", "kfilemetadata", "kguiaddons", "ki18n", "kiconthemes", "kio", "kitemviews",
      "kjobwidgets", "kparts", "kpty", "kservice", "kwidgetsaddons", "kwindowsystem", "kxmlgui",
      "libarchive >= 3.8.11", "libx11", "libzip", GLVND_MESA, "qtbase", "solid"], True),
    ("filelight", "26.08.3", "Graphical disk usage explorer", "GPL-2.0-only",
     ["kcolorscheme", "kcompletion", "kconfig", "kcoreaddons", "kcrash", "ki18n", "kio", "kirigami",
      "kjobwidgets", "kservice", "kwidgetsaddons", GLVND_MESA, "qqc2-desktop-style", "qtbase", "qtdeclarative"], False),
    ("kcalc", "26.08.3", "Scientific calculator", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "kcolorscheme", "kconfig", "kconfigwidgets", "kcoreaddons", "kcrash", "kguiaddons",
      "ki18n", "kiconthemes", "knotifications", "kwidgetsaddons", "kxmlgui", GLVND_MESA, "qtbase"], False),
    ("kcharselect", "26.08.3", "Unicode character selector", "GPL-2.0-or-later",
     ["kbookmarks", "kconfig", "kconfigwidgets", "kcoreaddons", "kcrash", "ki18n", "kiconthemes",
      "kwidgetsaddons", "kxmlgui", GLVND_MESA, "qtbase"], False),
    ("furrbyte-pkg-gui", "0.1.0", "Browse, install, and update native Furrbyte packages", "Upstream",
     ["furrbyte-furpkg", "kirigami", GLVND_MESA, "polkit", "qtbase", "qtdeclarative"], False),
)

DESKTOP_GROUPS = (
    ("furrbyte-desktop-tools", "Archive manager, calculator, character picker and disk usage explorer",
     ["ark >= 26.08.3-2", "filelight >= 26.08.3-2", "kcalc >= 26.08.3-2", "kcharselect >= 26.08.3-2"]),
)

RELEASES = {
    "ark": 2,
    "filelight": 2,
    "kcalc": 2,
    "kcharselect": 2,
    "furrbyte-desktop-tools": 2,
    "furrbyte-pkg-gui": 6,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--furpkg", required=True, type=Path)
    parser.add_argument("--sign-key", required=True, type=Path)
    parser.add_argument("--pubkey", required=True, type=Path)
    batch = parser.add_mutually_exclusive_group()
    batch.add_argument("--desktop", action="store_true", help="Package the desktop applications and software center")
    batch.add_argument("--openssh", action="store_true", help="Package the OpenSSH client and server")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    packages, groups = (DESKTOP_PACKAGES, DESKTOP_GROUPS) if args.desktop else (PACKAGES, GROUPS)
    if args.openssh:
        packages, groups = SSH_PACKAGES, ()
    for name, _, dependencies in groups:
        group = args.stages / name / "usr/share/furrbyte/package-groups"
        group.mkdir(parents=True, exist_ok=True)
        (group / f"{name}.txt").write_text("\n".join(dependencies) + "\n", encoding="utf-8")

    for name, version, desc, license_id, dependencies, library in (
        *packages, *((name, "1.0", desc, "MIT", deps, False) for name, desc, deps in groups),
    ):
        stage = args.stages / name
        if not stage.is_dir():
            raise FileNotFoundError(stage)
        release = RELEASES.get(name, 1)
        fields = {
            "schema_version": 1,
            "name": name,
            "version": version,
            "release": release,
            "architecture": "x86_64",
            "build_epoch": 1700000000,
            "description": desc,
            "license": license_id,
            "dependencies": dependencies,
            "triggers": ["ldconfig"] if library else [],
        }
        metadata = args.output / f"{name}.toml"
        if name in SSH_CONFIGS:
            fields["config_files"] = SSH_CONFIGS[name]
        metadata.write_text(
            "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items()), encoding="utf-8"
        )
        archive = args.output / f"{name}-{version}-{release}-x86_64.fur"
        subprocess.run(
            [args.furpkg, "pack", "--staging", stage, "--metadata", metadata,
             "--output", archive, "--sign-key", args.sign_key], check=True
        )
        subprocess.run([args.furpkg, "verify", "--pubkey", args.pubkey, archive], check=True)


if __name__ == "__main__":
    main()

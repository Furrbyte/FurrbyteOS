#!/usr/bin/env python3
"""Pack and sign the Wave 2 daily-driver optional package catalog and meta-groups."""

import argparse
import json
import os
from pathlib import Path
import subprocess

# (name, version, description, license, dependencies, ldconfig_trigger)
WAVE2_PACKAGES = (
    # Development, VCS, debuggers, editors
    ("git", "2.49.0", "Distributed version control system", "GPL-2.0-only",
     ["curl", "expat", "furrbyte-seed-core", "openssl", "pcre2", "zlib"], False),
    ("gdb", "16.2", "GNU source-level debugger and gdbserver", "GPL-3.0-or-later",
     ["expat", "furrbyte-seed-core", "python", "xz"], True),
    ("strace", "7.3", "Linux system call and signal tracer", "LGPL-2.1-or-later",
     ["furrbyte-seed-core"], False),
    ("neovim", "0.11.0", "Hyperextensible Vim-based text editor", "Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("vim", "9.1.1200", "Vi Improved modal text editor", "Vim",
     ["acl", "furrbyte-seed-core", "libcanberra"], False),
    ("nano", "8.4", "Simple terminal text editor", "GPL-3.0-or-later",
     ["furrbyte-seed-core", "zlib"], False),
    ("micro", "2.0.14", "Modern and intuitive terminal text editor", "MIT",
     [], False),
    ("lazygit", "0.49.0", "Terminal user interface for git commands", "MIT",
     [], False),
    ("gh", "2.69.0", "Official GitHub command-line tool", "MIT",
     [], False),
    ("git-delta", "0.18.2", "Syntax-highlighting pager for git and diff output", "MIT",
     ["furrbyte-seed-core"], False),
    ("hyperfine", "1.19.0", "Command-line benchmarking tool", "MIT OR Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("tokei", "12.1.2", "Fast source code line and language counter", "MIT OR Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("shfmt", "3.11.0", "Shell script parser and formatter", "BSD-3-Clause",
     [], False),

    # Modern CLI, shells, terminal utilities
    ("ripgrep", "14.1.1", "Fast recursive regex search tool (rg)", "MIT OR Unlicense",
     ["furrbyte-seed-core"], False),
    ("fd", "10.2.0", "Simple, fast and user-friendly alternative to find", "MIT OR Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("bat", "0.25.0", "Cat clone with syntax highlighting and git integration", "MIT OR Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("eza", "0.20.24", "Modern replacement for ls with colors and git status", "EUPL-1.2",
     ["furrbyte-seed-core"], False),
    ("fzf", "0.61.1", "General-purpose command-line fuzzy finder", "MIT",
     [], False),
    ("zoxide", "0.9.7", "Smarter cd command for your terminal", "MIT",
     ["furrbyte-seed-core"], False),
    ("starship", "1.27.0", "Cross-shell customizable prompt", "ISC",
     [], False),
    ("dust", "1.1.2", "Intuitive disk usage analyzer", "Apache-2.0",
     ["furrbyte-seed-core"], False),
    ("duf", "0.8.1", "Disk usage and free space utility", "MIT",
     [], False),
    ("procs", "0.14.10", "Modern replacement for ps", "MIT",
     ["furrbyte-seed-core"], False),
    ("bottom", "0.10.2", "Graphical process and system monitor for the terminal (btm)", "MIT",
     ["furrbyte-seed-core"], False),
    ("yq", "4.45.1", "Portable command-line YAML, JSON and XML processor", "MIT",
     [], False),
    ("glow", "2.1.0", "Render Markdown on the CLI", "MIT",
     [], False),
    ("tree", "2.2.1", "Recursive directory listing command", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("ncdu", "1.22", "NCurses interactive disk usage analyzer", "MIT",
     ["furrbyte-seed-core"], False),
    ("pv", "1.9.31", "Monitor progress of data through a pipeline", "GPL-3.0-or-later",
     ["furrbyte-seed-core"], False),
    ("mc", "4.8.33", "Midnight Commander visual file manager", "GPL-3.0-or-later",
     ["e2fsprogs", "furrbyte-seed-core", "glib"], False),
    ("screen", "5.0.0", "Full-screen window manager and terminal multiplexer", "GPL-3.0-or-later",
     ["furrbyte-seed-core", "libxcrypt", "linux-pam"], False),
    ("zsh", "5.9", "Extended Bourne shell with programmable completion", "MIT-Modern-Variant",
     ["furrbyte-seed-core", "libcap"], False),
    ("fish", "4.9.3", "Friendly interactive shell with autosuggestions", "GPL-2.0-only",
     [], False),

    # Networking, VPN, file transfer, web server
    ("wget", "1.25.0", "Network utility to retrieve files from the web", "GPL-3.0-or-later",
     ["furrbyte-seed-core", "openssl", "pcre2", "zlib"], False),
    ("rsync", "3.4.1", "Fast incremental file transfer and sync utility", "GPL-3.0-or-later",
     ["acl", "attr", "furrbyte-seed-core", "openssl", "popt"], False),
    ("nmap", "7.95", "Network exploration tool and security port scanner", "NPSL-0.95",
     ["furrbyte-seed-core", "libpcap", "lua", "openssl", "pcre2", "zlib"], False),
    ("mtr", "0.95", "Combines traceroute and ping into a live diagnostic tool", "GPL-2.0-only",
     ["furrbyte-seed-core"], False),
    ("tcpdump", "4.99.5", "Command-line network packet analyzer", "BSD-3-Clause",
     ["furrbyte-seed-core", "libpcap", "openssl"], False),
    ("iperf3", "3.18", "TCP, UDP and SCTP network bandwidth measurement tool", "BSD-3-Clause",
     ["furrbyte-seed-core", "openssl"], True),
    ("socat", "1.8.0.3", "Multipurpose relay for bidirectional data transfer", "GPL-2.0-only",
     ["furrbyte-seed-core", "openssl"], False),
    ("whois", "5.5.23", "Intelligent WHOIS client and mkpasswd utility", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "libxcrypt"], False),
    ("ethtool", "6.14", "Utility for controlling network drivers and hardware", "GPL-2.0-only",
     ["furrbyte-seed-core", "libmnl"], False),
    ("doggo", "1.0.5", "Modern command-line DNS client with DoH/DoT support", "GPL-3.0-only",
     [], False),
    ("curlie", "1.7.2", "Power of curl with the ease of use of HTTPie", "MIT",
     [], False),
    ("croc", "10.2.4", "Simple encrypted peer-to-peer file transfer", "MIT",
     [], False),
    ("rclone", "1.69.1", "Sync files to and from cloud storage providers", "MIT",
     [], False),
    ("caddy", "2.9.1", "Fast web server and reverse proxy with automatic HTTPS", "Apache-2.0",
     [], False),
    ("wireguard-tools", "1.0.20210914", "WireGuard VPN configuration utilities (wg, wg-quick)", "GPL-2.0-only",
     ["furrbyte-seed-core", "iproute2"], False),

    # System, hardware, storage, archives, backups, containers
    ("lsof", "4.99.4", "List open files and network sockets", "Zlib",
     ["furrbyte-seed-core"], True),
    ("dmidecode", "3.6", "Desktop Management Interface table decoder", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("nvme-cli", "2.13", "NVMe storage management command-line interface", "GPL-2.0-only",
     ["furrbyte-seed-core", "json-c", "libnvme"], False),
    ("smartmontools", "7.4", "Control and monitor S.M.A.R.T. storage devices", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "systemd"], False),
    ("gptfdisk", "1.0.10", "GUID partition table (GPT) manipulation tools (gdisk, sgdisk)", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "popt"], False),
    ("ntfs-3g", "2022.10.3", "Read-write NTFS filesystem driver and utilities", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], True),
    ("unzip", "6.0", "Extraction utility for .zip compressed archives", "Info-ZIP",
     ["furrbyte-seed-core"], False),
    ("zip", "3.0", "Compression and file packaging utility for .zip archives", "Info-ZIP",
     ["furrbyte-seed-core"], False),
    ("7zip", "24.09", "High compression ratio file archiver (7zz, 7z)", "LGPL-2.1-or-later",
     ["furrbyte-seed-core"], False),
    ("age", "1.2.1", "Simple, modern and secure file encryption tool", "BSD-3-Clause",
     [], False),
    ("restic", "0.17.3", "Fast, secure and efficient backup program", "BSD-2-Clause",
     [], False),
    ("distrobox", "1.8.1.2", "Run any Linux distribution tightly integrated in a container", "GPL-3.0-only",
     ["furrbyte-seed-core"], False),

    # GPU and Wayland tools
    ("nvtop", "3.2.0", "GPU process monitor for NVIDIA, AMD and Intel", "GPL-3.0-or-later",
     ["furrbyte-seed-core", "systemd"], False),
    ("vulkan-tools", "1.4.328", "Vulkan utilities and diagnostic tools (vulkaninfo, vkcube)", "Apache-2.0",
     ["furrbyte-seed-core", "wayland"], False),
    ("wayland-utils", "1.2.0", "Wayland diagnostic utilities including wayland-info", "MIT",
     ["furrbyte-seed-core", "libdrm", "wayland"], False),
    ("wl-clipboard", "2.2.1", "Wayland command-line copy/paste utilities (wl-copy, wl-paste)", "GPL-3.0-or-later",
     ["furrbyte-seed-core", "wayland"], False),

    # Programming languages, runtimes, media
    ("go", "1.24.2", "Go programming language compiler and toolchain", "BSD-3-Clause",
     [], False),
    ("nodejs", "22.14.0", "Node.js LTS JavaScript runtime with npm and npx", "MIT",
     ["furrbyte-seed-core"], False),
    ("rust", "1.93.1", "Rust programming language compiler (rustc) and Cargo", "MIT OR Apache-2.0",
     ["furrbyte-seed-core", "openssl", "zlib"], True),
    ("uv", "0.6.12", "Fast Python package and virtual environment manager", "MIT OR Apache-2.0",
     [], False),
    ("yt-dlp", "2025.03.31", "Feature-rich command-line audio and video downloader", "Unlicense",
     ["python"], False),
)

WAVE2_GROUPS = (
    ("furrbyte-dev-tools",
     "Git, debuggers, terminal editors and developer utilities",
     ["git", "gdb", "strace", "neovim", "vim", "nano", "micro",
      "lazygit", "gh", "git-delta", "hyperfine", "tokei", "shfmt"]),
    ("furrbyte-modern-cli",
     "Modern Rust/Go CLI replacements, shells and terminal tools",
     ["ripgrep", "fd", "bat", "eza", "fzf", "zoxide", "starship",
      "dust", "duf", "procs", "bottom", "yq", "glow", "tree",
      "ncdu", "pv", "mc", "screen", "zsh", "fish"]),
    ("furrbyte-net-tools",
     "Networking, diagnostics, WireGuard VPN, cloud sync and web server tools",
     ["wget", "rsync", "nmap", "mtr", "tcpdump", "iperf3", "socat",
      "whois", "ethtool", "doggo", "curlie", "croc", "rclone",
      "caddy", "wireguard-tools"]),
    ("furrbyte-sys-tools",
     "Storage, NVMe/SMART diagnostics, archives, encryption, backups and Distrobox",
     ["lsof", "dmidecode", "nvme-cli", "smartmontools", "gptfdisk",
      "ntfs-3g", "unzip", "zip", "7zip", "age", "restic", "distrobox"]),
    ("furrbyte-gpu-tools",
     "GPU monitoring, Vulkan and Wayland diagnostic and clipboard tools",
     ["nvtop", "vulkan-tools", "wayland-utils", "wl-clipboard"]),
    ("furrbyte-languages",
     "Go, Node.js LTS, Rust/Cargo and uv Python toolchain",
     ["go", "nodejs", "rust", "uv"]),
)


def discover_etc_configs(stage: Path) -> list[str]:
    etc_dir = stage / "etc"
    if not etc_dir.is_dir():
        return []
    configs = []
    for dp, _, fns in os.walk(etc_dir):
        for fn in fns:
            p = Path(dp) / fn
            if p.is_file() and not p.is_symlink():
                configs.append(p.relative_to(stage).as_posix())
    return sorted(configs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--furpkg", required=True, type=Path)
    parser.add_argument("--sign-key", required=True, type=Path)
    parser.add_argument("--pubkey", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    # Create meta-group staging trees
    for name, _, dependencies in WAVE2_GROUPS:
        group_dir = args.stages / name / "usr/share/furrbyte/package-groups"
        group_dir.mkdir(parents=True, exist_ok=True)
        (group_dir / f"{name}.txt").write_text("\n".join(dependencies) + "\n", encoding="utf-8")

    all_entries = (
        *WAVE2_PACKAGES,
        *((name, "1.0", desc, "MIT", deps, False) for name, desc, deps in WAVE2_GROUPS),
    )

    packed = 0
    for name, version, desc, license_id, dependencies, library in all_entries:
        stage = args.stages / name
        if not stage.is_dir():
            raise FileNotFoundError(f"Missing stage directory: {stage}")
        release = 1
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
        configs = discover_etc_configs(stage)
        if configs:
            fields["config_files"] = configs

        metadata = args.output / f"{name}.toml"
        metadata.write_text(
            "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items()),
            encoding="utf-8",
        )
        archive = args.output / f"{name}-{version}-{release}-x86_64.fur"
        subprocess.run(
            [str(args.furpkg), "pack", "--staging", str(stage), "--metadata", str(metadata),
             "--output", str(archive), "--sign-key", str(args.sign_key)],
            check=True,
        )
        subprocess.run(
            [str(args.furpkg), "verify", "--pubkey", str(args.pubkey), str(archive)],
            check=True,
        )
        packed += 1
        size_mb = archive.stat().st_size / (1024 * 1024)
        print(f"[{packed:2d}/{len(all_entries)}] SIGNED & VERIFIED: {archive.name} ({size_mb:.2f} MiB)")

    print(f"\nAll {packed} packages packed, signed, and verified into {args.output}")


if __name__ == "__main__":
    main()

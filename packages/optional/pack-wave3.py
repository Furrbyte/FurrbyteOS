#!/usr/bin/env python3
"""Pack and sign the Wave 3 popular Linux optional package catalog and meta-groups."""

import argparse
import json
import os
from pathlib import Path
import subprocess

# (name, version, description, license, dependencies, ldconfig_trigger)
WAVE3_PACKAGES = (
    # Power CLI, editors, file managers, shells, workflow runners
    ("zellij", "0.46.1", "Modern terminal workspace and multiplexer with batteries included", "MIT",
     [], False),
    ("helix", "25.07.1", "Post-modern modal text editor with built-in tree-sitter and LSP support", "MPL-2.0",
     ["furrbyte-seed-core"], False),
    ("yazi", "26.9.1", "Blazing-fast terminal file manager written in Rust", "MIT",
     [], False),
    ("lf", "34", "Fast and lightweight terminal file manager", "MIT",
     [], False),
    ("atuin", "18.26.0", "Magical SQLite-backed searchable shell history", "MIT",
     [], False),
    ("nushell", "0.117.0", "Modern shell that treats data as structured tables", "MIT",
     [], False),
    ("tealdeer", "1.9.1", "Very fast implementation of tldr command cheat sheets", "MIT OR Apache-2.0",
     [], False),
    ("gum", "0.15.2", "Tool for glamorous interactive shell scripts", "MIT",
     [], False),
    ("fx", "40.0.2", "Interactive terminal JSON viewer and processor", "MIT",
     [], False),
    ("gron", "0.7.1", "Make JSON greppable by transforming it into discrete assignments", "MIT",
     [], False),
    ("sd", "1.1.0", "Intuitive find and replace CLI alternative to sed", "MIT",
     [], False),
    ("ouch", "0.8.3", "Painless command-line compression and decompression utility", "MIT",
     [], False),
    ("entr", "5.7", "Run arbitrary commands when files change", "ISC",
     ["furrbyte-seed-core"], False),
    ("watchexec", "2.8.0", "Execute commands in response to file modifications", "Apache-2.0",
     [], False),
    ("direnv", "2.35.0", "Unclutter your .profile by loading per-directory environment variables", "MIT",
     [], False),
    ("just", "1.59.0", "Handy modern command runner and Makefile alternative", "CC0-1.0",
     [], False),
    ("task", "3.42.1", "Task runner and build tool written in Go (go-task)", "MIT",
     [], False),
    ("mise", "2026.12.3", "Polyglot dev tool version manager, env manager and task runner", "MIT",
     [], False),
    ("figlet", "2.2.5", "Program for making large ASCII-art text banners", "BSD-3-Clause",
     ["furrbyte-seed-core"], False),
    ("cmatrix", "2.0", "Console Matrix scrolling screen animation", "GPL-3.0-or-later",
     ["furrbyte-seed-core"], False),

    # Containers, Kubernetes, DevOps, Mesh VPN, Sync
    ("kubectl", "1.37.3", "Kubernetes command-line client", "Apache-2.0",
     [], False),
    ("helm", "4.3.2", "Kubernetes package manager", "Apache-2.0",
     [], False),
    ("k9s", "0.40.10", "Terminal UI to interact with Kubernetes clusters", "Apache-2.0",
     [], False),
    ("tofu", "1.13.11", "OpenTofu infrastructure-as-code CLI (open-source Terraform)", "MPL-2.0",
     [], False),
    ("lazydocker", "0.24.1", "Simple terminal UI for Docker and Docker Compose", "MIT",
     [], False),
    ("dive", "0.12.0", "Tool for exploring each layer in a container image", "MIT",
     [], False),
    ("docker-compose", "5.8.1", "Define and run multi-container applications with Compose", "Apache-2.0",
     [], False),
    ("crun", "1.31", "Fast and low-memory OCI container runtime", "GPL-2.0-or-later",
     [], False),
    ("fuse-overlayfs", "1.14", "FUSE implementation for rootless overlayfs containers", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "fuse3"], False),
    ("trivy", "0.77.0", "Comprehensive vulnerability and misconfiguration scanner", "Apache-2.0",
     [], False),
    ("sops", "3.9.4", "Simple and flexible tool for managing encrypted secrets", "MPL-2.0",
     [], False),
    ("cosign", "3.1.6", "Container and artifact signing and verification (Sigstore)", "Apache-2.0",
     [], False),
    ("hadolint", "2.15.1", "Smarter Dockerfile linter that validates best practices", "GPL-3.0-only",
     [], False),
    ("cloudflared", "2026.12.0", "Cloudflare Tunnel client", "Apache-2.0",
     [], False),
    ("tailscale", "1.106.4", "Zero-config WireGuard mesh VPN client and daemon", "BSD-3-Clause",
     [], False),
    ("syncthing", "2.1.7", "Open-source continuous peer-to-peer file synchronization", "MPL-2.0",
     [], False),

    # Languages, runtimes, databases, compilers, linters, Git tools
    ("bun", "1.4.5", "All-in-one fast JavaScript and TypeScript runtime, bundler and package manager", "MIT",
     ["furrbyte-seed-core"], False),
    ("deno", "2.9.8", "Modern, secure JavaScript and TypeScript runtime", "MIT",
     ["furrbyte-seed-core"], False),
    ("zig", "0.14.0", "Zig programming language compiler and C/C++ cross-compilation toolchain", "MIT",
     [], False),
    ("openjdk", "21.0.13", "Eclipse Temurin OpenJDK 21 LTS Java development kit", "GPL-2.0-only WITH Classpath-exception-2.0",
     ["alsa-lib", "furrbyte-seed-core", "libx11", "libxext", "libxi", "libxrender", "libxtst"], False),
    ("duckdb", "2.0.1", "Fast in-process analytical SQL database CLI", "MIT",
     ["furrbyte-seed-core"], False),
    ("ruff", "0.17.6", "Extremely fast Python linter and code formatter", "MIT",
     [], False),
    ("biome", "1.0.0", "Fast formatter and linter for JavaScript, TypeScript, JSON and CSS", "MIT OR Apache-2.0",
     [], False),
    ("shellcheck", "0.12.0", "Static analysis tool for shell scripts", "GPL-3.0-only",
     [], False),
    ("mold", "3.0.0", "Modern high-speed ELF linker", "MIT",
     ["furrbyte-seed-core"], False),
    ("ccache", "4.11.2", "Fast C/C++ compiler cache", "GPL-3.0-or-later",
     ["furrbyte-seed-core"], False),
    ("ast-grep", "0.51.3", "Structural code search, lint and rewrite tool using ASTs", "MIT",
     ["furrbyte-seed-core"], False),
    ("difftastic", "0.72.0", "Structural diff tool that understands syntax", "MIT",
     [], False),
    ("gitui", "0.28.1", "Blazing-fast terminal UI for git written in Rust", "MIT",
     [], False),
    ("tig", "2.5.12", "Text-mode ncurses interface for Git", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "pcre2"], False),
    ("onefetch", "3.3.0", "Command-line Git repository information tool", "MIT",
     ["furrbyte-seed-core"], False),

    # Web servers, cache/DB, HTTP/gRPC, TLS, downloaders
    ("nginx", "1.28.0", "High-performance HTTP server and reverse proxy", "BSD-2-Clause",
     ["furrbyte-seed-core", "libxcrypt", "openssl", "zlib"], False),
    ("valkey", "8.1.0", "High-performance in-memory key-value data store (Redis-compatible)", "BSD-3-Clause",
     ["furrbyte-seed-core", "openssl"], False),
    ("miniserve", "0.35.0", "CLI tool to serve files and directories over HTTP", "MIT",
     [], False),
    ("xh", "0.26.3", "Friendly and fast tool for sending HTTP requests", "MIT",
     [], False),
    ("oha", "1.17.0", "HTTP load generator with real-time terminal UI", "MIT",
     [], False),
    ("hey", "0.1.4", "Tiny HTTP load generator (ApacheBench replacement)", "Apache-2.0",
     [], False),
    ("grpcurl", "1.9.2", "Like cURL, but for gRPC services", "MIT",
     [], False),
    ("mkcert", "1.4.4", "Simple zero-config tool to make locally trusted development certificates", "BSD-3-Clause",
     [], False),
    ("step", "0.31.0", "Smallstep CLI for TLS certificates, SSH, JWT and cryptography", "Apache-2.0",
     [], False),
    ("aria2", "1.37.0", "Lightweight multi-protocol and multi-source download utility", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "libxml2", "openssl", "sqlite", "zlib"], False),

    # Media, documents, Wayland capture & automation
    ("imagemagick", "7.1.1-47", "Image viewing, conversion and manipulation command-line suite", "ImageMagick",
     ["bzip2", "cairo", "fontconfig", "freetype", "furrbyte-seed-core", "glib", "harfbuzz",
      "lcms2", "libjpeg-turbo", "libpng", "libxml2", "pango", "xz", "zlib"], True),
    ("pandoc", "3.14", "Universal markup and document converter", "GPL-2.0-or-later",
     [], False),
    ("typst", "0.15.1", "Modern markup-based typesetting system", "Apache-2.0",
     [], False),
    ("grim", "1.4.1", "Grab screenshots from a Wayland compositor", "MIT",
     ["furrbyte-seed-core", "libjpeg-turbo", "libpng", "pixman", "wayland"], False),
    ("slurp", "1.5.0", "Select a region in a Wayland compositor", "MIT",
     ["cairo", "furrbyte-seed-core", "libxkbcommon", "wayland"], False),
    ("wtype", "0.4", "xdotool type equivalent for Wayland", "MIT",
     ["furrbyte-seed-core", "libxkbcommon", "wayland"], False),

    # System administration, hardware, networking, SSH, passwords, security
    ("net-tools", "2.10", "Classic Linux networking utilities (ifconfig, netstat, arp, route)", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("traceroute", "2.1.6", "Tracks the route taken by packets over an IP network", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("sysstat", "12.7.7", "System performance monitoring tools (iostat, mpstat, pidstat, sar)", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "lm-sensors"], False),
    ("iotop", "1.27", "Simple top-like I/O monitor for Linux (iotop-c)", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("hdparm", "9.65", "Utility to view and tune SATA/IDE hard disk parameters", "BSD-1-Clause",
     ["furrbyte-seed-core"], False),
    ("parted", "3.6", "GNU disk partition manipulation program and libparted", "GPL-3.0-or-later",
     ["furrbyte-seed-core"], True),
    ("fio", "3.39", "Flexible I/O tester and storage benchmark", "GPL-2.0-only",
     ["curl", "furrbyte-seed-core", "openssl", "zlib"], False),
    ("stress-ng", "0.18.12", "Comprehensive system stress testing tool", "GPL-2.0-or-later",
     ["acl", "furrbyte-seed-core", "kmod", "libjpeg-turbo", "libxcrypt", "mesa", "zlib"], False),
    ("lshw", "B.02.20", "Detailed hardware configuration lister", "GPL-2.0-only",
     ["furrbyte-seed-core"], False),
    ("inxi", "3.3.37", "Full-featured CLI system and hardware information script", "GPL-3.0-or-later",
     ["furrbyte-seed-core"], False),
    ("sshpass", "1.10", "Non-interactive SSH password provider", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], False),
    ("autossh", "1.4g", "Automatically restart SSH sessions and tunnels", "BSD-3-Clause",
     ["furrbyte-seed-core", "openssh-client"], False),
    ("sshfs", "3.7.3", "FUSE client based on the SSH File Transfer Protocol", "GPL-2.0-only",
     ["furrbyte-seed-core", "fuse3", "glib", "openssh-client"], False),
    ("gping", "1.21.0", "Ping, but with a live terminal graph", "MIT",
     [], False),
    ("proxychains-ng", "4.17", "Hook preloader to redirect TCP connections through SOCKS/HTTP proxies", "GPL-2.0-or-later",
     ["furrbyte-seed-core"], True),
    ("pass", "1.7.4", "Standard Unix password manager using GPG", "GPL-2.0-or-later",
     ["furrbyte-seed-core", "gnupg", "tree"], False),
    ("gopass", "1.15.15", "Slightly more awesome standard Unix password manager for teams", "MIT",
     [], False),
    ("pwgen", "2.08", "Password generator for memorable and secure passwords", "GPL-2.0-only",
     ["furrbyte-seed-core"], False),
    ("gitleaks", "8.24.0", "Detect hardcoded secrets like passwords and API keys in git repos", "MIT",
     [], False),
    ("ffuf", "2.1.0", "Fast web fuzzer written in Go", "MIT",
     [], False),
)

WAVE3_GROUPS = (
    ("furrbyte-power-cli",
     "Top modern terminal apps: zellij, helix, yazi, atuin, nushell, just, mise and more",
     ["zellij", "helix", "yazi", "lf", "atuin", "nushell", "tealdeer",
      "gum", "fx", "gron", "sd", "ouch", "entr", "watchexec",
      "direnv", "just", "task", "mise", "figlet", "cmatrix"]),
    ("furrbyte-devops",
     "Kubernetes, OpenTofu, Compose, OCI containers, Tailscale, Syncthing and Cloudflared",
     ["kubectl", "helm", "k9s", "tofu", "lazydocker", "dive", "docker-compose",
      "crun", "fuse-overlayfs", "trivy", "sops", "cosign", "hadolint",
      "cloudflared", "tailscale", "syncthing"]),
    ("furrbyte-code-tools",
     "Bun, Deno, Zig, OpenJDK 21, DuckDB, Ruff, Biome, ShellCheck, mold, ccache and Git TUIs",
     ["bun", "deno", "zig", "openjdk", "duckdb", "ruff", "biome",
      "shellcheck", "mold", "ccache", "ast-grep", "difftastic",
      "gitui", "tig", "onefetch"]),
    ("furrbyte-web-servers",
     "Nginx, Valkey (Redis), miniserve, xh, oha, hey, grpcurl, mkcert, step and aria2",
     ["nginx", "valkey", "miniserve", "xh", "oha", "hey",
      "grpcurl", "mkcert", "step", "aria2"]),
    ("furrbyte-media-docs",
     "ImageMagick, Pandoc, Typst and Wayland screenshot/automation tools (grim, slurp, wtype)",
     ["imagemagick", "pandoc", "typst", "grim", "slurp", "wtype"]),
    ("furrbyte-admin-security",
     "System benchmarks, disk/network admin, SSHFS/autossh, ProxyChains, pass/gopass and scanners",
     ["net-tools", "traceroute", "sysstat", "iotop", "hdparm", "parted",
      "fio", "stress-ng", "lshw", "inxi", "sshpass", "autossh", "sshfs",
      "gping", "proxychains-ng", "pass", "gopass", "pwgen", "gitleaks", "ffuf"]),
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

    for name, _, dependencies in WAVE3_GROUPS:
        group_dir = args.stages / name / "usr/share/furrbyte/package-groups"
        group_dir.mkdir(parents=True, exist_ok=True)
        (group_dir / f"{name}.txt").write_text("\n".join(dependencies) + "\n", encoding="utf-8")

    all_entries = (
        *WAVE3_PACKAGES,
        *((name, "1.0", desc, "MIT", deps, False) for name, desc, deps in WAVE3_GROUPS),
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

    print(f"\nAll {packed} Wave 3 packages packed, signed, and verified into {args.output}")


if __name__ == "__main__":
    main()

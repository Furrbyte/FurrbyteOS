# Packages (`packages/`)

## Repository package groups

| Group | Contents | Installation |
| --- | --- | --- |
| Base system | Kernel, boot tools, systemd, storage, networking, package manager | Developer Beta 1 ISO |
| Desktop | KDE Plasma, SDDM, PipeWire and desktop applications | Developer Beta 1 ISO |
| Everyday desktop tools | Ark, KCalc, KCharSelect and Filelight | `sudo furpkg install furrbyte-desktop-tools` |
| Terminal and development tools | `jq`, `tmux` and `htop` | `sudo furpkg install furrbyte-cli-tools` |
| Hardware diagnostics | `lspci` from `pciutils` and `lsusb` from `usbutils` | `sudo furpkg install furrbyte-hardware-tools` |
| Developer tools | `git`, `gdb`, `strace`, `neovim`, `vim`, `nano`, `micro`, `lazygit`, `gh`, `git-delta`, `hyperfine`, `tokei`, `shfmt` | `sudo furpkg install furrbyte-dev-tools` |
| Modern CLI and shells | `ripgrep`, `fd`, `bat`, `eza`, `fzf`, `zoxide`, `starship`, `dust`, `duf`, `procs`, `bottom`, `yq`, `glow`, `tree`, `ncdu`, `pv`, `mc`, `screen`, `zsh`, `fish` | `sudo furpkg install furrbyte-modern-cli` |
| Networking and cloud | `wget`, `rsync`, `nmap`, `mtr`, `tcpdump`, `iperf3`, `socat`, `whois`, `ethtool`, `doggo`, `curlie`, `croc`, `rclone`, `caddy`, `wireguard-tools` | `sudo furpkg install furrbyte-net-tools` |
| System, storage and archives | `lsof`, `dmidecode`, `nvme-cli`, `smartmontools`, `gptfdisk`, `ntfs-3g`, `unzip`, `zip`, `7zip`, `age`, `restic`, `distrobox` | `sudo furpkg install furrbyte-sys-tools` |
| GPU and Wayland diagnostics | `nvtop`, `vulkan-tools`, `wayland-utils`, `wl-clipboard` | `sudo furpkg install furrbyte-gpu-tools` |
| Languages and runtimes | `go`, `nodejs`, `rust`, `uv` | `sudo furpkg install furrbyte-languages` |
| Power CLI and editors | `zellij`, `helix`, `yazi`, `lf`, `atuin`, `nushell`, `tealdeer`, `gum`, `fx`, `gron`, `sd`, `ouch`, `entr`, `watchexec`, `direnv`, `just`, `task`, `mise`, `figlet`, `cmatrix` | `sudo furpkg install furrbyte-power-cli` |
| DevOps, containers and VPN | `kubectl`, `helm`, `k9s`, `tofu`, `lazydocker`, `dive`, `docker-compose`, `crun`, `fuse-overlayfs`, `trivy`, `sops`, `cosign`, `hadolint`, `cloudflared`, `tailscale`, `syncthing` | `sudo furpkg install furrbyte-devops` |
| Languages, DB and code tools | `bun`, `deno`, `zig`, `openjdk`, `duckdb`, `ruff`, `biome`, `shellcheck`, `mold`, `ccache`, `ast-grep`, `difftastic`, `gitui`, `tig`, `onefetch` | `sudo furpkg install furrbyte-code-tools` |
| Web servers and HTTP/TLS | `nginx`, `valkey`, `miniserve`, `xh`, `oha`, `hey`, `grpcurl`, `mkcert`, `step`, `aria2` | `sudo furpkg install furrbyte-web-servers` |
| Media, docs and Wayland capture | `imagemagick`, `pandoc`, `typst`, `grim`, `slurp`, `wtype` | `sudo furpkg install furrbyte-media-docs` |
| Admin, benchmarks and security | `net-tools`, `traceroute`, `sysstat`, `iotop`, `hdparm`, `parted`, `fio`, `stress-ng`, `lshw`, `inxi`, `sshpass`, `autossh`, `sshfs`, `gping`, `proxychains-ng`, `pass`, `gopass`, `pwgen`, `gitleaks`, `ffuf` | `sudo furpkg install furrbyte-admin-security` |
| SSH client | `ssh`, `scp`, `sftp` and key management | `sudo furpkg install openssh-client` |
| SSH server | `sshd.service`, SFTP subsystem and SSH client | `sudo furpkg install openssh-server` |

Run `sudo furpkg update` to refresh package metadata. You can install each tool by package name. The optional groups are signed `.fur` packages with dependency lists. They use the existing TUF repository and dependency resolver. See the [everyday software guide](../docs/development/daily-use.md) for installing office and media applications through Discover.

## Currently Implemented (`M2 Minimal Pipeline`)

- [`packages/core/gzip/recipe.toml`](core/gzip/recipe.toml) — Declarative recipe metadata (`schema_version = 1`, upstream source IDs from `sources.lock`, build/runtime dependencies, phases `prepare`/`build`/`check`/`install`, normalized ownership `0:0`, `SOURCE_DATE_EPOCH`, expected outputs and ELF binaries).
- [`packages/core/gzip/build.sh`](core/gzip/build.sh) — Phase-driven Bash recipe executed inside an offline, read-only-rootfs sandbox by `build/scripts/build-package.sh` / `furrbyte_build build-package`.

The same runner builds bzip2, xz, zlib and [file](core/file/recipe.toml). The file recipe checks its freshly compiled signature database against text and ELF inputs. `package-dag` orders the recipes using their declared dependencies.

On the Linux builder, run this from the checkout to build `file` and its dependencies:

```sh
bash build/scripts/build-packages.sh --workspace ~/furrbyte-workspace --fetch file
```

Omit `file` to build the full catalog. The command uses the native rootfs at `work/rootfs-m2-base` and the packer at `artifacts/m3/furpkg` under the workspace. Each consumer sees the staged outputs of its transitive dependencies over the read-only base. Their manifest hashes enter its cache key. The final output directory contains the archives, package metadata and `batch.json` with SHA-256 digests and the dependencies used for each build. It appears under `artifacts/m2/batches` only after every package succeeds.

The [M2 package workflow](../.github/workflows/m2-packages.yml) runs the full catalog on GitHub-hosted Linux runners. It reconstructs the toolchain from pinned public Furrbyte archives, then uploads the unsigned `m2-packages-x86_64` development artifact. Repository signing remains a separate release step.

## Building optional tools

When staging `nvidia-utils 580.196.11`, run `bash packages/optional/install-nvidia-sleep.sh EXTRACTED_NVIDIA_DRIVER NVIDIA_UTILS_STAGE` before signing. Release 5 adds the matching NVIDIA suspend, hibernate and resume units, the VT-switch helper and the system-sleep hook. Declare `bash`, `kbd`, `systemd` and `util-linux` alongside the existing graphics dependencies. The vendor unit links attach the helpers to the corresponding systemd sleep transactions on install and upgrade.

Download the release archives from upstream. The [build recipe](optional/build.sh) lists their filenames and SHA-256 digests and verifies all sources before extracting them. Run `bash packages/optional/build.sh SOURCE_DIR STAGES_DIR` in the Furrbyte native builder with a fresh staging directory. [The packaging script](optional/pack.py) signs the resulting stages and package groups using local development keys.

The [desktop recipe](optional/build-desktop.sh) builds the KDE tools, libarchive and libzip. Stage `package-manager/gui` in the same output directory under `furrbyte-pkg-gui`, then package the desktop batch with `pack.py --desktop`. The desktop build pins [KDE Gear](https://kde.org/info/releases-26.08.3/), [libarchive](https://github.com/libarchive/libarchive/releases/tag/v3.8.11), and [libzip](https://libzip.org/download/) releases by SHA-256.

Run `bash packages/optional/build-openssh.sh SOURCE_DIR FRESH_STAGES_DIR` in the native Furrbyte builder with PAM and OpenSSL headers, then sign both stages with `pack.py --openssh`. The recipe verifies the [OpenSSH portable release](https://www.openssh.org/releasenotes.html) tarball and creates host keys on the installed machine at service startup. See the [SSH setup guide](../docs/development/daily-use.md#ssh-access-from-another-computer).

[The Wave 2 packaging script](optional/pack-wave2.py) packs, signs, and verifies the expanded daily-driver optional catalog (69 standalone tools/languages plus 6 curated `furrbyte-*` package groups), automatically discovering `/etc` `config_files` and attaching `ldconfig` triggers where needed. [The Wave 3 packaging script](optional/pack-wave3.py) adds 87 more popular Linux applications, runtimes, DevOps/container tools, web/cache servers and utilities plus 6 more `furrbyte-*` package groups.

- [jq releases](https://github.com/jqlang/jq/releases)
- [tmux releases](https://github.com/tmux/tmux/releases)
- [libevent releases](https://github.com/libevent/libevent/releases)
- [libusb releases](https://github.com/libusb/libusb/releases)
- [PCI Utilities releases](https://cdn.kernel.org/pub/software/utils/pciutils/)
- [USB Utilities releases](https://cdn.kernel.org/pub/linux/utils/usb/usbutils/)

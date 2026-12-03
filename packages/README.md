# Packages (`packages/`)

## Repository package groups

| Group | Contents | Installation |
| --- | --- | --- |
| Base system | Kernel, boot tools, systemd, storage, networking, package manager | Developer Beta 1 ISO |
| Desktop | KDE Plasma, SDDM, PipeWire and desktop applications | Developer Beta 1 ISO |
| Terminal and development tools | `jq`, `tmux` and `htop` | `sudo furpkg install furrbyte-cli-tools` |
| Hardware diagnostics | `lspci` from `pciutils` and `lsusb` from `usbutils` | `sudo furpkg install furrbyte-hardware-tools` |

Run `sudo furpkg update` to refresh package metadata. You can install each tool by package name. The two optional groups are signed `.fur` packages with dependency lists. They use the existing TUF repository and dependency resolver.

## Currently Implemented (`M2 Minimal Pipeline`)

- [`packages/core/gzip/recipe.toml`](core/gzip/recipe.toml) — Declarative recipe metadata (`schema_version = 1`, upstream source IDs from `sources.lock`, build/runtime dependencies, phases `prepare`/`build`/`check`/`install`, normalized ownership `0:0`, `SOURCE_DATE_EPOCH`, expected outputs and ELF binaries).
- [`packages/core/gzip/build.sh`](core/gzip/build.sh) — Phase-driven Bash recipe executed inside an offline, read-only-rootfs sandbox by `build/scripts/build-package.sh` / `furrbyte_build build-package`.

## Building optional tools

Download the release archives from upstream. The [build recipe](optional/build.sh) lists their filenames and SHA-256 digests and verifies all sources before extracting them. Run `bash packages/optional/build.sh SOURCE_DIR STAGES_DIR` in the Furrbyte native builder with a fresh staging directory. [The packaging script](optional/pack.py) signs the resulting stages and package groups using local development keys.

- [jq releases](https://github.com/jqlang/jq/releases)
- [tmux releases](https://github.com/tmux/tmux/releases)
- [libevent releases](https://github.com/libevent/libevent/releases)
- [libusb releases](https://github.com/libusb/libusb/releases)
- [PCI Utilities releases](https://cdn.kernel.org/pub/software/utils/pciutils/)
- [USB Utilities releases](https://cdn.kernel.org/pub/linux/utils/usb/usbutils/)

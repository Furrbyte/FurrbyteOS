# Installer Subsystem (`installer/`)

**Status:** Whole-disk CLI, graphical Qt/QML 4-step EN/RU wizard, Ventoy/USB ISO-file initramfs boot, and Dual-Boot alongside Windows (`--mode alongside` / `--mode use-partition`) LUKS2+Btrfs installations are verified end-to-end in QEMU (`8/8` Rust unit tests, `52/52` E2E checks).

## Architecture & Installation Modes

The [Rust backend](src/) (`libfurinstall` / `furrbyte-installer`) enforces fail-closed device identity verification (canonical path, expected disk serial with the kernel disk sequence number when a hardware serial is unavailable, exact byte size, and mount guards) before any partitioning, formatting, LUKS2 encryption, Btrfs subvolume creation (`@`, `@home`, `@var-log`, `@snapshots`), or signed `.fur` package installation:

| Mode (`--mode`) | Behavior & Partition Layout | Target Safety Guards |
| --- | --- | --- |
| `alongside` | Appends `512 MiB` `ext4` `/boot` (`FURRBYTEBOOT`) + LUKS2+Btrfs into the widest `1 MiB`-aligned unallocated GPT gap (`sfdisk --append`), mounts an existing FAT32 Windows/OS ESP read-write **without formatting it**, generates `Windows Boot Manager` chainloader in GRUB when `\EFI\Microsoft\Boot\bootmgfw.efi` exists, preserves any existing `\EFI\BOOT\BOOTX64.EFI`, and registers `Furrbyte Linux` (`\EFI\furrbyte\grubx64.efi`) via `efibootmgr` | Requires GPT table, valid unmounted `vfat` ESP (`C12A7328-...`), and `>= 12.5 GiB` contiguous free space |
| `use-partition` | Encrypts and formats **only** a chosen non-protected partition into LUKS2+Btrfs while sharing the existing FAT32 ESP (`>= 64 MiB` free check before formatting; stores kernel/initramfs under `\EFI\furrbyte\`) | Explicitly refuses mounted partitions, ESP, Microsoft Reserved (`E3C9E316-...`), and Windows Recovery (`DE94BBA4-...`) |
| `wipe-disk` | Partitioned GPT from scratch (`512 MiB` FAT32 ESP `FURRBYTEESP` + LUKS2+Btrfs root), installs standalone GRUB to both `\EFI\BOOT\BOOTX64.EFI` and `\EFI\furrbyte\grubx64.efi` | Requires the whole disk to have zero mounted partitions |

Additional capabilities added for Developer Beta 1:
- **Disk & layout inspection:** `furrbyte-installer list-disks` and `furrbyte-installer inspect-disk --device <dev>` emit read-only JSON listing models, serials, GPT partitions, Windows markers (`NTFS`/MSR/WinRE), detected ESP, and unallocated free regions.
- **Secure secret passing & post-install finalization:** `--passwords-json-stdin` passes `luks_passphrase`, `user_password`, and `root_password` over stdin (`PROGRESS <pct> <msg>` reported on stderr), configures timezone/locale/groups (`wheel`, `audio`, `video`, `input`) and `systemd` units (`NetworkManager`, `bluetooth`, AppArmor, firewall, SDDM, PipeWire), and runs `ldconfig`, `depmod -a`, `glib-compile-schemas`, and `gtk-update-icon-cache` inside the installed root.
- **Ventoy & USB ISO-File Live Boot Initramfs:** [`build-initramfs.sh`](scripts/build-initramfs.sh) bundles `exfat.ko`, `ntfs3.ko`, and `insmod`, first checks `blkid -c /dev/null -L FURRBYTE_LIVE` (CD-ROM/DD USB) and falls back to scanning attached storage partitions (`exfat`/`vfat`/`ntfs3`/`ext2-4`/`btrfs`) for a `FURRBYTE_LIVE` `.iso` file via `losetup`, keeping the backing USB partition mounted read-only at `/run/furrbyte-usb` across `switch_root`.

## Qt6/QML Frontend (`ui/`)

The [Qt frontend](ui/) (`furrbyte-installer-ui 0.2.0-11`) provides a 4-step guided wizard (**Disk -> Account -> Review -> Install**) with live **EN / RU** language switching, proportional visual partition bar, safety-badged mode cards, optional single shared password (or separate disk encryption password), collapsible technical details/install logs, **Reboot Now** button, write-free dry-run, and PolicyKit elevation via [`org.furrbyte.installer.policy`](ui/policy/org.furrbyte.installer.policy) (passwordless in Live ISO mode via Live-only rules, admin password enforced on installed systems).

## Verification

- Offline Rust unit suite: `10 passed; 0 failed` (`cargo test --lib --bins --offline`).
- [`verify_beta1_dualboot.py`](../tests/boot/verify_beta1_dualboot.py) (**13/13 PASS**): simulated Windows 11 GPT disk (`100 MiB` ESP + MSR + `4 GiB` `C:` + `25 GiB` mid-disk free gap + `512 MiB` WinRE at disk end), unprivileged `furuser` `inspect-disk`/`plan` via `lsblk`/`udevadm`, `--mode alongside` installation with custom user `alex` + live `furuser` cleanup + setuid `sudo`, NVRAM `Furrbyte Linux` boot, GRUB `Windows Boot Manager` check, and bit-for-bit preservation of Windows EFI and partition hashes.
- [`verify_ventoy_iso_boot.py`](../tests/boot/verify_ventoy_iso_boot.py) (**5/5 PASS**): boots the kernel and `initramfs` over emulated USB xHCI storage containing the raw `.iso` inside a GPT partition (no CD-ROM attached), verifies `exfat` + `ntfs3` module loading, `/run/furrbyte-usb` + `/run/furrbyte-live` (`360` packages) persistence, and Live Plasma 6 Wayland autologin.
- [`verify_m10_gui_polkit.py`](../tests/boot/verify_m10_gui_polkit.py) (**19/19 PASS**): Live ISO SDDM autologin directly into Plasma 6 Wayland, passwordless Live Software Center & GUI 4-step installer (`Ctrl+I` flow), detached encrypted boot enforcing SDDM password greeter & KDE Polkit admin password dialog (zero Live bypass files), laptop/PC drivers & daemons, Flatpak + Flathub + KDE Discover + XDG Desktop Portals, GSettings `minimize,maximize,close` + `/etc/bashrc` prompt, live `apt`-style `furpkg` over `https://repo.furrbyte.org`, and live/installed Firefox `161.0.1-2` Wayland launches.
- [`verify_m8_m9_live_install.py`](../tests/boot/verify_m8_m9_live_install.py) (**16/16 PASS**): whole-disk CLI install, `list-disks` & Desktop shortcut, dual-console boxed LUKS2 wrong-passphrase rejection, Btrfs subvols, bare-metal laptop/PC drivers/`linux-firmware`/Mesa/Wi-Fi/BlueZ/`efibootmgr`/Firefox `161.0.1-2`, live `https://repo.furrbyte.org` HTTPS TUF sync, and reboot persistence.

The CLI reads installation credentials from `--passwords-json-stdin` with the fields `luks_passphrase`, `user_password` and `root_password`. For a read-only plan, `--luks-passphrase-stdin` also accepts one line. The boot console uses the US layout. Choose 8–511 printable ASCII characters for the disk passphrase. New installations use Argon2id.

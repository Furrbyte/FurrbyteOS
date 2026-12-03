# Live ISO Subsystem (`iso/`)

**Status:** Deterministic Developer Beta 1 Live ISO verified end-to-end across all four QEMU E2E suites (Ventoy USB ISO-file boot, CLI, GUI Polkit + Firefox Wayland, and Dual-Boot alongside simulated Windows 11).

The image boots through UEFI (`EFI/BOOT/BOOTX64.EFI` and El Torito `efiboot.img`) and GRUB `2.14` (`if serial ...`, `part_msdos` + Rock Ridge `-r`, `console=ttyS0,115200n8 console=tty0`) into a Zstd-compressed SquashFS root (`Linux 6.18.66-furrbyte-alpha`) with a writable OverlayFS layer. Its unified `initramfs` ([`build-initramfs.sh`](../installer/scripts/build-initramfs.sh)) embeds `exfat.ko` and `ntfs3.ko` to mount `FURRBYTE_LIVE` either directly (DD USB / CD-ROM) or by locating the `.iso` file inside Ventoy/USB partitions via `losetup` (preserving `/run/furrbyte-usb` across `switch_root`). It embeds **326** signed `.fur` archives for offline installation alongside a live 326-package signed TUF repository client. In Live mode only, [`build-live-iso.py`](../build/scripts/build-live-iso.py) configures passwordless SDDM autologin straight into KDE Plasma 6 Wayland as `furuser`, disables automatic screen locking (`kscreenlockerrc`), and enables passwordless Live Polkit actions (`49-furrbyte-live-nopasswd.rules`) — while systems installed from the `326` signed `.fur` archives enforce standard SDDM password login and KDE Polkit admin authentication. The reproducible image builder uses `--source-date-epoch 1700000000` (byte-for-bit reproducible across clean builds).

## Developer Beta 1 Image & Checksum

- **ISO file:** `furrbyte-developer-beta1-x86_64.iso` (`5452 MiB` / `5,717,121,024` bytes)
- **SHA-256:** `722038f67dd7ccced6ff3b2d3cf164786132223c072758cd9aa1901e3374cbd1`
- **Desktop & Default Browser:** KDE Plasma `6.7.6` Wayland (`Qt 6.10.3`, `SDDM 0.21.0`, `PulseAudioQt 1.8.1`), **Mozilla Firefox `161.0.1`** (`BrowserApplication=firefox.desktop`), executable **Install Furrbyte Linux** shortcut on Desktop (launching the 4-step EN/RU `furrbyte-installer-ui 0.2.0-5` wizard), and **Furrbyte Software Center** pinned on the Plasma panel (`furrbyte-branding 0.1.0-4`).
- **Bare-Metal Drivers & Firmware Included:** `linux-firmware 20261124-1`, `wireless-regdb 2026.09.03-1`, `linux 6.18.66-2` modules (`amdgpu`, `i915`, `xe`, `radeon`, `nouveau`, `iwlwifi`, `ath10k`/`11k`/`12k`, `rtw88`/`rtw89`, `mt76`, `brcmfmac`, `btusb`, `r8169`/`igb`/`igc`, HDA/SOF audio, `hid-multitouch`/`i2c-hid-acpi`), `mesa 26.3.1-2` + `llvm 19.1.7-2` (`X86;AMDGPU`) DRI + Vulkan (`radeon`, `intel`, `intel_hasvk`, `lvp`), `wpa_supplicant 2.11`, `networkmanager 1.52.0-2` Wi-Fi, `bluez 5.88`, `efivar 39`, `efibootmgr 18`.

## Booting in QEMU / VMware / Physical UEFI Hardware (Ventoy or Direct USB)

1. Verify `furrbyte-developer-beta1-x86_64.iso` matches `722038f67dd7ccced6ff3b2d3cf164786132223c072758cd9aa1901e3374cbd1` (`Get-FileHash -Algorithm SHA256` on Windows or `sha256sum` on Linux).
2. Ensure firmware is set to **UEFI mode with Secure Boot disabled** (Secure Boot key enrollment / UKI signing remain open for a subsequent release).
3. On physical hardware, place the whole ISO on a **Ventoy** flash drive (Normal mode or GRUB2 mode — the initramfs natively detects and loop-mounts the `.iso` file from `exfat`/`vfat`/`ntfs3`/`ext2-4`/`btrfs` partitions even if Ventoy's hook skips custom `/init`; direct DD/raw mode via Rufus or balenaEtcher also works).
4. Choose **Furrbyte Linux Live (UEFI)** from GRUB — it boots directly into the KDE Plasma 6 desktop as `furuser` with no SDDM login prompt and no password prompt when launching **Install Furrbyte Linux** (`furuser` fallback TTY/admin password remains `furuser`:`furrbyte`, `root` password `furrbyte-root`). Live mode runs completely in RAM/OverlayFS and leaves internal drives untouched until installation is explicitly confirmed.
5. For QEMU/VM VMs: allocate 2+ vCPUs, 4+ GiB RAM, and a >=20 GiB virtual disk (`30 GiB` recommended for dual-boot testing).

All four QEMU E2E suites passed on this exact ISO: **5/5** Ventoy USB ISO-file boot (`verify_ventoy_iso_boot.py`), **16/16** whole-disk CLI (`verify_m8_m9_live_install.py`), **18/18** GUI Live Autologin + Installed SDDM/Polkit + Firefox Wayland (`verify_m10_gui_polkit.py`), and **9/9** Dual-Boot alongside simulated Windows 11 (`verify_beta1_dualboot.py`) — **48/48 PASS**. Note that physical bare-metal laptop/PC booting remains to be verified on target hardware.

See [project status](../docs/development/current-status.md#developer-beta-1), [security review](../docs/security/alpha-security-review.md), and [installer notes](../installer/README.md).

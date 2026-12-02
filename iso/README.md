# Live ISO Subsystem (`iso/`)

**Status:** Deterministic Developer Alpha RC2 Live ISO verified end-to-end in QEMU (CLI & graphical KDE Polkit).

The image boots through UEFI and GRUB into a SquashFS root (`Linux 6.18.66-furrbyte-alpha`) with a writable OverlayFS layer. It embeds 309 signed `.fur` archives for offline installation alongside a live 309-package signed TUF repository client. The reproducible image builder is [`build-live-iso.py`](../build/scripts/build-live-iso.py) (`--source-date-epoch 1700000000`, byte-for-bit reproducible across clean builds).

## Developer Alpha RC2 Image & Checksum

Use `furrbyte-developer-alpha-rc2-x86_64.iso` (`4147 MiB` / `4,348,370,944` bytes). Its SHA-256 is `76d8e15d64bb95cd718031435fcfd1082429d37274c9101432cf4a03b1a8966c`.

1. If you received the `.7z.001` and `.7z.002` volumes, put both in the same folder and extract `.001` with 7-Zip. On Windows, use `Get-FileHash -Algorithm SHA256 <iso-path>` to verify the extracted ISO matches the SHA-256 above.
2. Create an x86-64 Linux VM with UEFI, 2+ virtual CPUs, 4 GiB of RAM, and an optional disposable virtual disk (12 GiB recommended for testing encrypted installation). On VMware Workstation (`25.0.0`), connect the ISO as a virtual CD/DVD drive (keep **Accelerate 3D graphics** disabled if needed for fallback software/llvmpipe stability).
3. Boot **Furrbyte Linux Live (UEFI)** from the GRUB menu and sign in as `furuser` with password `furrbyte` (`furuser` belongs to `wheel` for KDE Polkit administrative prompts).

The prior build verified Live desktop login in VMware Workstation 25.0.0 with PulseAudioQt 1.8.1 ([KDE bug 516975](https://bugs.kde.org/show_bug.cgi?id=516975)). RC2 retains PulseAudioQt 1.8.1, updates core packages (`OpenSSL 3.6.5`, `curl 8.23.0`, `Linux 6.18.66` with `vmwgfx`, `vmxnet3`, `pvscsi`, NVMe, and ES1371/AC97/HDA audio), and passed both CLI (**25/25**) and graphical KDE Polkit (**15/15**) full install cycles in QEMU.

See the [verification coverage](../docs/development/current-status.md#developer-alpha), [security review](../docs/security/alpha-security-review.md), and [installer notes](../installer/README.md).

# Live ISO Subsystem (`iso/`)

**Status:** Developer Alpha Live ISO verified locally in QEMU and VMware Workstation.

The image boots through UEFI and GRUB into a SquashFS root with a writable OverlayFS layer. It includes a signed package set for offline installation. The image builder is [`build-live-iso.py`](../build/scripts/build-live-iso.py).

## Test on VMware Workstation

Use `furrbyte-developer-alpha-vmware-fix-x86_64.iso`. Its SHA-256 is `a25084cbbfb9cb86c3ce502686746163b0a915febe82f4a0b40d05cb690ebbd5`.

1. If you received the `.7z.001` and `.7z.002` volumes, put both in the same folder and extract `.001` with 7-Zip. On Windows, use `Get-FileHash -Algorithm SHA256 <iso-path>` to compare the extracted ISO against the hash above.
2. Create an x86-64 Linux VM with UEFI, 2 virtual CPUs, and 4 GiB of RAM. Connect the ISO as a virtual CD/DVD drive and disable **Accelerate 3D graphics** for this test configuration. A virtual disk is optional for Live.
3. Boot **Furrbyte Linux Live (UEFI)** from the GRUB menu and sign in as `furuser` with password `furrbyte`.

VMware Workstation 25.0.0 verified the Live desktop in this configuration with no virtual sound card. The updated image includes KDE PulseAudioQt 1.8.1, which resolves the black screen after login observed on the previous build. [KDE bug 516975](https://bugs.kde.org/show_bug.cgi?id=516975)

The encrypted installation test uses QEMU and the CLI backend with a disposable 12 GiB virtual disk. See the [verification coverage](../docs/development/current-status.md#developer-alpha) and [installer notes](../installer/README.md).

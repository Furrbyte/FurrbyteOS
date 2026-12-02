# Installer Subsystem (`installer/`)

**Status:** Both CLI and graphical Qt/KDE Polkit LUKS2+Btrfs installations are verified end-to-end in QEMU.

## Responsibility

The [Rust backend](src/) validates the target disk serial and size, creates GPT and an EFI system partition, installs signed `.fur` packages into an encrypted LUKS2 volume with Btrfs subvolumes (`@`, `@home`, `@log`, `@snapshots`), registers the signed `dev` TUF repository in the target root, and configures `wheel` + bootloader entries cleanly. The [Qt frontend](ui/) exposes device probing, planning, write-free dry run, and destructive installation authorized via [`org.furrbyte.installer.policy`](ui/policy/org.furrbyte.installer.policy) and `pkexec`.

Boot the [Live ISO](../iso/README.md) to use **Install Furrbyte Linux**. For testing, use a VM with a disposable virtual disk. **Dry Run** validates the request without writing to the disk. **Format & Install** erases the selected disk after confirmation and KDE Polkit password authentication (`furuser` / `furrbyte`).

[`verify_m8_m9_live_install.py`](../tests/boot/verify_m8_m9_live_install.py) (**25/25 PASS**) and [`verify_m10_gui_polkit.py`](../tests/boot/verify_m10_gui_polkit.py) (**15/15 PASS**) verify live Plasma launch, graphical Polkit authorization, destructive LUKS2+Btrfs install onto a 12 GiB disposable disk, ISO detachment, passphrase handling, detached Plasma boot, live VPS 309-package TUF sync, and reboot persistence. See the [milestone journal](../docs/development/autonomous-progress.md).

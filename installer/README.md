# Installer Subsystem (`installer/`)

**Status:** CLI installation verified end to end in QEMU. The Qt installer has passed a graphical dry run.

## Responsibility

The [Rust backend](src/) validates the target disk serial and size, creates GPT and an EFI system partition, and installs signed packages into an encrypted LUKS2 volume with Btrfs subvolumes. The [Qt frontend](ui/) exposes planning, dry run, and the installation flow.

Boot the [Live ISO](../iso/README.md) to use **Install Furrbyte Linux**. For testing, use a VM with a disposable virtual disk. **Dry Run** validates the request without writing to the disk. **Format & Install** erases the selected disk. The complete graphical installation and its Polkit authorization remain pending verification.

[`verify_m8_m9_live_install.py`](../tests/boot/verify_m8_m9_live_install.py) creates a disposable 12 GiB virtual disk and verifies the CLI installation, ISO removal, LUKS2 passphrase handling, the installed desktop, and reboot. The [milestone journal](../docs/development/autonomous-progress.md) lists the reports.

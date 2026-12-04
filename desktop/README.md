# Desktop Subsystem (`desktop/`)

**Status:** KDE Plasma 6 Wayland and SDDM verified in the local Developer Alpha.

## Responsibility

Furrbyte packages Plasma 6.7.6, Qt 6.10.3, SDDM, PipeWire, and the KDE desktop applications. The local desktop configuration is in [`kde/`](kde/). The [Live ISO guide](../iso/README.md) covers VMware startup and the PulseAudioQt 1.8.1 fix for black screens after login.

The QEMU tests cover Plasma Wayland, application startup and the default audio sink. The VMware smoke test covers Live login and session stability with 3D acceleration disabled and no virtual sound card.

The `furrbyte-branding` package installs [the VMware cursor helper](kde/systemd/70-furrbyte-vmware-cursor) at `/usr/libexec/furrbyte-vmware-cursor` with mode 0755. Its `/usr/lib/systemd/user-environment-generators/70-furrbyte-vmware-cursor` symlink points to that helper. Plasma reads the generator at login. [SDDM](kde/sddm/10-furrbyte-wayland.conf) runs the greeter compositor through the helper so the pointer also appears on the password screen. On VMware it requests a software cursor unless the administrator has set `KWIN_FORCE_SW_CURSOR`.

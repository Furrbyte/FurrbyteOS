# System Components Inventory

This document maps Furrbyte Linux components across M1 bootstrap stages and subsequent milestones (`M2`–`M10`). Exact pinned upstream source versions for M1 are maintained in [`bootstrap/manifests/sources.lock`](../../bootstrap/manifests/sources.lock) and step ordering in [`build/manifests/m1-build-plan.toml`](../../build/manifests/m1-build-plan.toml).

---

## 1. Milestone M1 — Bootstrap Components (LFS 13.0-systemd Aligned)

### Stage 0: `bootstrap-toolchain` (Cross-Compilation Toolchain)
Built against host tools into `$FURRBYTE_WORKSPACE/tools`, targeting `x86_64-furrbyte-linux-gnu`:
- `binutils-pass1` (`binutils 2.46.0`) — Cross-assembler and cross-linker
- `gcc-pass1` (`gcc 15.2.0` + `gmp 6.3.0`, `mpfr 4.2.2`, `mpc 1.3.1`) — Stage 1 C/C++ cross-compiler (no target libc yet)
- `linux-api-headers` (`linux 6.18.10` LTS) — Sanitized kernel UAPI headers into target sysroot
- `glibc-bootstrap` (`glibc 2.43` + `glibc-fhs-1.patch`) — Target C library in sysroot
- `libstdc++-pass1` (`gcc 15.2.0`) — Target C++ standard library

### Stage 1: `cross-temp-tools` (Cross-Compiled Temporary Rootfs Tools)
Cross-compiled into `$FURRBYTE_WORKSPACE/rootfs` so Stage 2 can enter an isolated chroot:
- `m4`, `ncurses`, `bash`, `coreutils`, `diffutils`, `file`, `findutils`, `gawk`, `grep`, `gzip`, `make`, `patch`, `sed`, `tar`, `xz`, `binutils-pass2`, `gcc-pass2`

### Stage 2: `chroot-temp-tools` (In-Chroot Temporary Build Tools)
Built inside the isolated target environment prior to final system installation:
- `gettext`, `bison`, `perl`, `Python`, `texinfo`, `util-linux`

### Stage 3: `base-system` (Final Target Userspace)
Full native rebuild inside the isolated environment to eliminate any host toolchain residue:
- **Core Runtime & Compression:** `iana-etc`, `tzdata`, `glibc`, `zlib`, `bzip2`, `xz`, `lz4`, `zstd`, `libxcrypt`, `libcap`, `attr`, `acl`
- **Toolchain & Build Self-Hosting:** `binutils`, `gcc`, `gmp`, `mpfr`, `mpc`, `m4`, `flex`, `bison`, `pkgconf`, `make`, `autoconf`, `automake`, `libtool`, `gperf`, `patch`
- **Shell, Text & File Utilities:** `bash`, `coreutils`, `diffutils`, `file`, `findutils`, `gawk`, `grep`, `gzip`, `ncurses`, `readline`, `sed`, `tar`, `texinfo`, `bc`, `psmisc`, `procps-ng`
- **Scripting, Crypto & System Libraries:** `openssl`, `elfutils`, `expat`, `gdbm`, `gettext`, `libffi`, `perl`, `Python`, `flit_core`, `packaging`, `wheel`, `setuptools`, `markupsafe`, `jinja2`, `ninja`, `meson`
- **Init, Login, Storage & Boot:** `kmod`, `dbus`, `systemd 259.1`, `shadow`, `util-linux`, `e2fsprogs`, `iproute2`, `kbd`, `grub 2.14` (`x86_64-efi`)

### Stage 4: `kernel-boot` (Kernel, System Configuration, UEFI Image)
- `linux-kernel` (`linux 6.18.10` LTS) — `bzImage` with VirtIO/AHCI/NVMe/ext4/GPT/UEFI support
- `rootfs-config` — FHS hierarchy, `/etc/os-release`, `/etc/passwd`/`group`/`shadow`, `fstab`, `systemd` unit presets, unprivileged test account
- `uefi-disk-image` — Rootless GPT image (FAT32 ESP + GRUB EFI + ext4 rootfs) ready for QEMU/OVMF

---

## 2. Out-of-Scope for M1 (Future Milestones)

| Component | Target Milestone | Current Status |
| --- | --- | --- |
| Automated recipe runner & chroot/namespace sandbox | **M2** (Build Infrastructure) | Not implemented |
| `furpkg`, `furbuild`, `furrepo`, `furverify`, `.fur` format | **M3** (`furpkg`) | Spec drafted only |
| Signed Ed25519 package repositories | **M4** (Repository) | Spec drafted only |
| Kernel hardening, MAC (SELinux/AppArmor), LUKS2, seccomp | **M5** (Security Core) | Not implemented |
| NetworkManager, DNS security, `Everyday`/`Privacy`/`Isolated` profiles | **M6** (Networking & Privacy) | Not implemented |
| KDE Plasma 6, Wayland, Qt 6, SDDM, PipeWire, Furrbyte theme | **M7** (Desktop) | Not implemented |
| Native Furrbyte UEFI/GPT/LUKS2/Btrfs installer | **M8** (Installer) | Not implemented |
| Bootable Live ISO | **M9** (Live ISO) | Not implemented |
| Integrated Furrbyte Alpha release | **M10** (Alpha) | Not implemented |

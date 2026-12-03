# Furrbyte Linux Developer Alpha (RC2) Security Review

- **Target image:** `furrbyte-developer-alpha-rc2-x86_64.iso` (`4,348,370,944` bytes / `4147 MiB`)
- **SHA-256:** `76d8e15d64bb95cd718031435fcfd1082429d37274c9101432cf4a03b1a8966c`
- **Reproducibility (`--source-date-epoch 1700000000`):** Byte-for-bit reproducible across two clean ISO builds (`iso_byte_reproducible: true`, `squashfs_bit_identical: true`, `efiboot_img_bit_identical: true`)
- **SBOM:** 309 signed `.fur` archives verified and recorded in SPDX-2.3 (`furrbyte-developer-alpha-rc2-x86_64.spdx.json`)

---

## 1. Remediated Focused Upstream Findings

The prior focused Developer Alpha review flagged three core security-sensitive packages (`OpenSSL 3.6.1`, `curl 8.12.1`, and `Linux 6.18.10`). All three were refreshed in [alpha-sources.lock](../../bootstrap/manifests/alpha-sources.lock), verified against upstream checksums/PGP signatures, compiled locally, rebuilt into `.fur` packages, and verified end-to-end inside QEMU:

| Package | Previous | Updated (RC2) | Source Provenance Verification | Runtime Verification |
| --- | --- | --- | --- | --- |
| `openssl` | `3.6.1-1` | `3.6.5-1` | `openssl-3.6.5.tar.gz` SHA-256 `a2157c2830efdec3788939b00c9b0638306d3f0bbb76dc4832ee503bb397df98` (`.sha256` verified) | `OpenSSL 3.6.5` in QEMU + zero missing DSOs |
| `curl` | `8.12.1-1` | `8.23.0-1` | `curl-8.23.0.tar.xz` SHA-256 `8dadd7d2536a314f982ad05a651b713f426bf7d02cc2c76cffb9796f2218e6c5`, GPG `GOODSIG 5CC908FDB71E12C2` / `VALIDSIG 27EDEAF22F3ABCEB50DB9A125CC908FDB71E12C2` | `curl 8.23.0` built against `OpenSSL/3.6.5` in QEMU |
| `furrbyte-linux-kernel` | `6.18.10-1` | `6.18.66-1` | `linux-6.18.66.tar.xz` SHA-256 `ec20b4abccab56c0656ae93aa869d650b3436edb6a88cf557b66fb44911811a9`, GPG `GOODSIG 38DBBDC86092693E` / `VALIDSIG 647F28654894E3BD457199BE38DBBDC86092693E` | `6.18.66-furrbyte-alpha` + regenerated `initramfs-6.18.66-furrbyte-alpha.img` booted in Live & LUKS2 QEMU runs |

---

## 2. Repository, Installer & Runtime Controls

- **Package & TUF verification:** All 309 archives in the Live ISO and in the read-only signed public development repository (`http://2.27.106.95:8080`, `root=v2`, `targets=v37`, `snapshot=v37`, `timestamp=v37`) passed Ed25519 signature verification and TUF metadata validation. The remote mirror holds only public signed metadata and `.fur` archives (zero private keys).
- **Privileged-bit policy:** SUID/SGID/file capabilities in package verification and TUF repo publication remain restricted to the explicit allowlist (`shadow`, `util-linux`, `dbus`, `polkit`, `linux-pam`), enforced by `furpkg verify` and `furrepo add --allow-privileged-bits`.
- **Live ISO hygiene:** Sanitized `machine-id` (`sanitized_machine_id: true`) and zero private signing keys (`private_keys_present: false`).
- **Graphical privilege escalation (KDE Polkit):** Verified live on Plasma 6 Wayland with [40-furrbyte-admin.rules](../../desktop/kde/polkit/40-furrbyte-admin.rules), [org.furrbyte.installer.policy](../../installer/ui/policy/org.furrbyte.installer.policy), and the Software Center policy (`verify_m10_gui_polkit.py`: **15/15 PASS**).
- **Installed system baseline:** Verified in QEMU (`verify_m8_m9_live_install.py`: **25/25 PASS**): explicit target disk serial/size guardrails, GPT + ESP + LUKS2 root encryption (wrong-passphrase rejection confirmed), Btrfs subvolumes (`@`, `@home`, `@log`, `@snapshots`), AppArmor active (`aa-enabled`), `nftables` default-drop firewall (`policy drop`), and zero failed systemd units.

---

## 3. Open Scope Deferred to Developer Beta

1. **Full 309-package automated CVE audit:** RC2 remediation targeted the focused `OpenSSL`, `curl`, and `Linux` findings; automated continuous CVE matching across all 309 packages in the SPDX-2.3 inventory remains scheduled for Developer Beta.
2. **UEFI Secure Boot & UKI signing:** Installer and Live ISO currently target standard UEFI boot; Secure Boot key enrollment, shim/UKIs, and signed kernel images remain open.
3. **Production TUF key ceremony & TPM2 LUKS2 enrollment:** Offline root hardware-key ceremony and optional TPM2 PCR sealing remain scoped for post-Alpha milestones per [security-baseline.md](security-baseline.md).

---

## 4. Developer Beta 1 Addendum (`furrbyte-developer-beta1-x86_64.iso`)

- **Target image:** `furrbyte-developer-beta1-x86_64.iso` (`5,763,119,104` bytes / `5496 MiB`, SHA-256 `2eeed6ef814f85e7ad055a94bf41fb0a8f2dd00dabe61f3933d48e2331d9b20f`)
- **Reproducibility (`--source-date-epoch 1700000000`):** Byte-for-bit reproducible across two clean ISO builds (`iso_byte_reproducible: true`, `squashfs_bit_identical: true`, `efiboot_img_bit_identical: true`, `iso_efi_bootx64_present_and_identical: true`, `live_autologin: true`) with sanitized `machine-id` and `private_keys_present: false`.
- **Expanded SBOM & TUF Inventory:** All **340** signed `.fur` archives in the ISO and **343** signed archives on the read-only public VPS mirror (`http://2.27.106.95:8080`, `root=v2`, `targets=v51`, `snapshot=v51`, `timestamp=v51`, `340` base incl. `sudo 1.9.17p1-1` + optional `htop 3.4.1-1`, `btop 1.4.6-1`, `fastfetch 2.72.0-1`, zero private keys) are verified and recorded in `furrbyte-developer-beta1-x86_64.spdx.json`.
- **Additional Verified Upstream Provenance:** Mozilla **Firefox `161.0.1`** binary tarball verified via Mozilla PGP (`GOODSIG 678E455D76767AA3` / `VALIDSIG`) alongside 37 hardware/graphics/network/GTK3/laptop/utility sources pinned in [alpha-sources.lock](../../bootstrap/manifests/alpha-sources.lock), plus `sudo 1.9.17p1` and `fastfetch 2.72.0`.
- **Per-Package Privileged-Bit Allowlist & TUF Cache Checks (`libfur` / `furpkg 0.1.0-5`):** Even during `apt`-style `furpkg upgrade`, `furpkg full-upgrade`, and `furpkg install <pkg>`, [repo.rs](../../package-manager/libfur/src/repo.rs) pre-verifies every downloaded `.fur` archive against the explicit `PRIVILEGED_PACKAGE_ALLOWLIST` (`dbus`, `shadow`, `util-linux`, `polkit`, `linux-pam`, `sudo`) and rejects setuid/setgid payloads on any other package fail-closed before opening a filesystem transaction, while reusing local cached archives only after exact SHA-256 and length verification against signed `targets.json`.
- **Live vs Installed Auth & Ventoy Mount Boundary:** Live-ISO-only overrides (`/etc/sddm.conf.d/20-furrbyte-live-autologin.conf`, `/home/furuser/.config/kscreenlockerrc`, and `/etc/polkit-1/rules.d/49-furrbyte-live-nopasswd.rules`) exist strictly inside the Live SquashFS image (`build-live-iso.py`), whereas installed systems built from the `340` signed `.fur` packages contain zero Live bypass files, remove the pre-baked Live demo user `furuser` whenever a custom user is created, ship real setuid `sudo 1.9.17p1-1` (`%wheel` + PAM `system-auth`), and enforce both SDDM login password and KDE Polkit admin password prompts (`verify_m10_gui_polkit.py`: **19/19 PASS**). When booting `.iso` files from Ventoy/USB partitions via `exfat.ko`/`ntfs3.ko` in `initramfs`, `/run/furrbyte-usb` remains mounted read-only so target disks and USB media remain protected (`verify_ventoy_iso_boot.py`: **5/5 PASS**).
- **Installer & Dual-Boot Safety Controls:** [lib.rs](../../installer/src/lib.rs) enforces fail-closed serial/size/mount checks, unprivileged read-only `lsblk`/`udevadm` disk inspection fallback (avoiding root requirements for UI layout probing), secret delivery via stdin (`--passwords-json-stdin`), masked dual-console LUKS2 passphrase prompting (`furrbyte-askpass`), protected OS partition refusal (ESP, Microsoft Reserved, Windows Recovery) in `--mode use-partition`, live `furuser` cleanup on custom username creation, and non-destructive unallocated-gap partitioning without overwriting existing Windows EFI binaries in `--mode alongside` (**12/12 PASS** in `verify_beta1_dualboot.py`), plus **5/5 PASS** (`verify_ventoy_iso_boot.py`), **19/19 PASS** (`verify_m10_gui_polkit.py`), and **16/16 PASS** (`verify_m8_m9_live_install.py`).
- **Remaining Open Security Items:** Broader physical hardware UEFI/Secure Boot verification (Secure Boot currently must remain disabled), optional TPM2 LUKS2 binding, production offline root HSM key ceremony, and automated continuous CVE matching across all 340/343 SPDX-2.3 & TUF packages.

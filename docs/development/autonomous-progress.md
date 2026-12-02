# Furrbyte Linux — Autonomous Development Progress (`M3`–`M10`)

**Repository:** `https://github.com/Furrbyte/FurrbyteOS`  
**Starting Checkpoint:** `698b5b6` (`origin/main`)  
**Last Updated:** 2026-12-02  
**Primary Local Builder:** WSL2 Debian 13 `furrbyte-builder` (`furbuild`, `20 vCPU`, `32 GiB RAM`, `/home/furbuild/furrbyte-workspace`) — **all OS/package builds run locally on PC**  
**Live Signed TUF Dev Repo Mirror (VPS):** `http://2.27.106.95:8080` (`furrbyte-dev-repo.service`, read-only `/srv/furrbyte/repo/`, zero private keys on VPS; all signing strictly local)

---

## Immutable Baseline Anchor

- **M1 Final Baseline:** `/home/furbuild/furrbyte-workspace/artifacts/checkpoints/m1-final-baseline/furrbyte-m1-x86_64.img`
- **SHA-256:** `c749156d87ada4cb212891bd7590e41754e0323770879e831f36c46a41e0e477`
- **Target Rust Toolchain Archive:** `/home/furbuild/furrbyte-workspace/artifacts/m2/rust/furrbyte-rustc-1.93.1-x86_64.tar.xz` (`d15463489a1264fabfd8144c005cdec10e27d744529f98fed0da88d5dd03b4d6`)
- **Rule:** Never mutate `$WS/rootfs` or `$WS/artifacts/checkpoints/m1-final-baseline/`. All work runs on isolated rootfs copies and disposable VM disks.

---

## Milestone Status Matrix

| ID | Milestone / Stage | Status | Dependencies | Acceptance Summary | Verified Evidence / Commits |
| --- | --- | --- | --- | --- | --- |
| **M1** | Bootstrap + Targeted Test Audit | **PASS** | — | Bootable UEFI/systemd base (`10/10` QEMU), `libffi`/`binutils`/`gcc`/Stage 3 audited | `033a3d2`, `ca69777`, `docs/development/m1-test-audit.md` |
| **M1-EX** | Known M1 Exceptions (`gprofng tmpdir/gp-gmon`, `systemd test-execute` missing testdata) | **KNOWN_EXCEPTION** | M1 | Tracked explicitly; non-blocking for M3 | `docs/development/m1-test-audit.md` |
| **M2-MVP** | Minimal M2 Pipeline (`gzip 1.14`) & Rust `1.93.1` Toolchain | **PASS** | M1 | Offline ro-rootfs build, cache hit, `31/31` reproducible `gzip`, Rust `1.93.1` + QEMU smoke | `b81a514`, `0f090a3`, `698b5b6` |
| **M2-EXT** | Expandable Recipe Catalog & DAG (`furrbyte_build`) | **PASS** | M2-MVP, M3.0 | Multi-package types (`gzip`, `zlib`, `bzip2`, `xz`) + DAG resolver (`package-dag`) + `.fur` handoff via `furpkg pack` | `packages/core/{zlib,bzip2,xz}/`, `m2_builder.py` DAG + shared-lib verifier, 4 offline M2 `.fur` builds PASS, `68/68` pytest |
| **M3.0** | First Local `furpkg` + `libfur` (`.fur` v1, SQLite + WAL FS tx) | **PASS** | M2-MVP | `pack`/`inspect`/`verify`/`init`/`install`/`list`/`info`/`verify-installed`/`remove`/`recover` + `gzip` local & Furrbyte QEMU + negative tests + 2-pack compare | `3d2a01f`, `ADR-0008`, `libfur` tests, `67/67` pytest, QEMU `qemu-m3-e2e.json` PASS |
| **M3.1** | Dependencies, Non-SemVer Versions, Config Preservation, Triggers | **PASS** | M3.0 | Version/revision comparator, deterministic planner, conflicts, reverse-dep protection, config preservation, declarative triggers | `3d2a01f`, verified in `libfur` + QEMU (`M31_DEPS_AND_PROTECTION_OK=1`) |
| **M3.2** | Transactional Upgrades & Fault-Injection Crash Recovery | **PASS** | M3.1 | Upgrade planner, multi-point fault injection + `recover`, concurrent lock test, 2-version package upgrade | `3d2a01f`, verified in `libfur` + QEMU (`M32_UPGRADE_CONFIG_RECOVER_OK=1`) |
| **M3.3** | Base System Assembled from Verified `.fur` Packages | **PASS** | M3.2, M2-EXT | 64 signed `.fur` packages installed into fresh rootfs (`furrbyte-m33-x86_64.img`, SHA-256 `975dff3a...`), booted 10/10 in QEMU with live `furpkg` & TUF HTTP ops | `build/scripts/assemble-packaged-rootfs.py`, `qemu-m33-boot.json` (`10/10`), `qemu-m33-live-pkg.json` (`BASE_PACKAGE_COUNT=64`, `M33_LIVE_PACKAGED_OS_VERIFIED=1`) |
| **M4** | Local Signed TUF Repository (`furrepo` + client) | **PASS** | M3.2 | Ed25519 TUF (`root`/`targets`/`snapshot`/`timestamp`), dev keys outside Git, client fetch/install/upgrade + negative & key-rotation tests | `27ae2c7`, `ADR-0009`, `libfur` `9/9` Rust tests (6 TUF attacks + root rotation), `furpkg` (`f4eeab02...`), `furrepo` (`ce2c7dc1...`), loopback HTTP E2E & live QEMU `qemu-m4-tuf.json` PASS |
| **M5** | Security Core (MAC AppArmor, Firewall, Service Hardening, LUKS2 kernel) | **PASS** | M3.3, M4 | Linux `6.18.10-furrbyte-alpha`, AppArmor 4.0.3 enforced (`2` profiles incl. live `systemd-timesyncd` + root deny probe), KSPP sysctls, `nftables 1.1.1`, `cryptsetup 2.7.5` + `btrfs-progs 6.13` LUKS2+Btrfs subvols, `0` failed units | `ADR-0010`, `alpha-x86_64.config`, `alpha-sources.lock`, `qemu-m56-boot.json` (`10/10`), `qemu-m56-verify.json` (`M5_SECURITY_CORE_VERIFIED=1`, `M5_LUKS2_BTRFS_VERIFIED=1`) |
| **M6** | Networking (NetworkManager, DNS, CA certs, NTP) & Privacy Profiles | **PASS** | M5 | `NetworkManager 1.52.0`, `curl 8.12.1`, Mozilla CA bundle, `systemd-timesyncd`, live VPS TUF sync (`http://2.27.106.95:8080`), link toggle reconnect, `Everyday`/`Privacy`/`Isolated` nftables enforcement | `privacy/profiles/furrbyte-profile`, `security/firewall/furrbyte-*.nft`, `qemu-m56-verify.json` (`M6_HTTPS_TLS_VERIFIED=1`, `M6_VPS_TUF_SYNC_OK=1`, `M6_ISOLATED_BLOCKED_EXTERNAL_OK=1`, `M6_PRIVACY_DNS53_BLOCKED_OK=1`, `M6_NETWORKING_AND_PROFILES_VERIFIED=1`) |
| **M7** | KDE Plasma 6 Wayland, Core Apps, Browser & Kirigami software center | **PASS (automated QEMU + GUI Polkit)** | M6 | SDDM, Plasma Wayland, PipeWire audio, Software Center and packaged apps | Plasma 6.7.6, Qt 6.10.3, KF6 6.32.0, SDDM 0.21.0. Curated 309 signed `.fur` archives, verified in QEMU (`qemu-m10-rc2-install.json` 25/25 and `qemu-m10-gui-polkit-install.json` 15/15 including `furrbyte-pkg-gui` + `pkexec` KDE Polkit). |
| **M8** | Rust Installer Backend + Qt/QML UI + LUKS2/Btrfs | **PASS (CLI + GUI Polkit E2E)** | M7 | Explicit target, encrypted install, detached boot, Plasma and live TUF | Verified in QEMU with both CLI (`25/25`) and graphical Qt/KDE Polkit (`15/15`): device guardrails, write-free dry runs, live KDE Polkit password auth, 309-package LUKS2+Btrfs install, wrong/right LUKS2 unlock, Plasma Wayland, audio, zero failed units, and reboot. |
| **M9** | UEFI Live ISO & Recovery Scenario | **PASS (reproducible RC2 ISO)** | M8 | UEFI Live ISO -> live Plasma -> encrypted install -> detached Plasma boot | `furrbyte-developer-alpha-rc2-x86_64.iso` (`4147 MiB`, SHA-256 `76d8e15d64bb95cd718031435fcfd1082429d37274c9101432cf4a03b1a8966c`), 309 signed `.fur` archives, byte-reproducible (`iso_byte_reproducible: true` across two clean builds with `--source-date-epoch 1700000000`). See the [Live ISO guide](../../iso/README.md). |
| **M10** | First Developer Alpha End-to-End Verification | **PASS (RC2 Verified)** | M7 + M9 | CLI + GUI Polkit QEMU cycles, SBOM, focused security remediation, reproducibility | Remediated focused findings (`OpenSSL 3.6.5`, `curl 8.23.0`, `Linux 6.18.66-furrbyte-alpha`), published 309-package signed VPS TUF mirror (`http://2.27.106.95:8080`, `targets=v37`, `timestamp=v37`), emitted SPDX-2.3, passed `25/25` CLI + `15/15` GUI Polkit QEMU checks, and proved ISO byte reproducibility. See [alpha-security-review.md](../security/alpha-security-review.md). |

---

## Verified Desktop Build

- Local Phase 7.4 ran in the WSL2 builder root. The exact build script is `$WS/build/build-m7-phase-7.4.sh`. Final log `$WS/logs/m7/phase-7.4-resume-21.log`, signed package selection `$WS/artifacts/m7/selected-packages`, and staged desktop root `$WS/work/rootfs-m7-packaged`.
- Desktop disk and report are in `$WS/artifacts/m7/furrbyte-m7-x86_64.img` and `$WS/artifacts/m7/qemu-m7-desktop-final.json`. The assembly script is `$WS/build/assemble-m7-image.py`. The previous console ISO also passed the 14-check regression in `$WS/logs/m7/qemu-m8-m9-core-regression.json`.
- Windows artifact directory `E:/FurrbyteLinux/workspace/artifacts` contains the Developer Alpha ISO, its build report and SPDX inventory, the graphical QEMU reports and screenshots, the rebuild measurements, and the focused security review.
- The build uses Qt 6 throughout. X11-specific mouse and touchpad backends were disabled for Plasma Desktop. XWayland remains packaged. The Qt build lacks CUPS, so the KDE desktop portal was omitted from this build.
- The installer creates SDDM and Polkit service users in the packaged target. The separately signed pam_systemd module registers graphical sessions with logind. The user manager drop-in sets XDG_RUNTIME_DIR, enabling the session D-Bus socket, PipeWire and WirePlumber.
- `furrbyte-session-defaults-0.1.0-2` includes `etc/ld.so.conf.d/00-furrbyte-usr-lib.conf`. A host `ldconfig -r` otherwise cached Qt under `/lib`, which caused Qt to resolve its plugin and QML directories under `/` in the packaged root. The explicit `/usr/lib` entry keeps Qt's prefix at `/usr` after both native and scoped cache updates.
- The software center and Qt installer embed their QML modules under the standard Qt import path (`QTP0001 NEW`). The graphical QEMU suite now launches both QML frontends to detect import failures before testing the installer backend.
- `linux-pam-1.7.0-2` sets mode `4755` on the root-owned `usr/sbin/unix_chkpwd` in its staging tree before `furpkg pack --allow-privileged-bits`. This is the only file with privileged bits in that archive. Plasma uses the PAM helper to validate the session user's password on screen unlock. The graphical ISO verification checks the installed owner and mode in live and installed boots.
- Interactive QEMU runs used the SDDM password prompt, launched Konsole, Dolphin, Kate, System Settings, the software center and the Qt installer, and verified password unlock after Plasma locked the screen. The software center displayed 309 installed packages. The installer returned `DRY_RUN_VALIDATED` from its GUI with the virtual disk unchanged at the checked offset. The automated encrypted installation run exercises the CLI backend.
- The installed system rebooted and powered off successfully. The serial shutdown log records warnings when systemd attempts to unmount `/home` before the Plasma user manager stops and detach the encrypted root mapping during shutdown.
- VMware Workstation 25.0.0 reproduced the black screen after SDDM login with 3D acceleration disabled and no sound card. `plasmashell` and `kded6` repeatedly segfaulted in PulseAudioQt 1.8.0. KDE fixed the null audio port and profile handling in [bug 516975](https://bugs.kde.org/show_bug.cgi?id=516975). The local Phase 7.4 script now builds `pulseaudio-qt-1.8.1-1` from KDE's signed release archive. The source SHA-256 is `79619c55b94808aa7d307fb234ad39a1096d088f21f806be0e788be79a76b3c9`.
- The updated `furrbyte-developer-alpha-vmware-fix-x86_64.iso` has SHA-256 `a25084cbbfb9cb86c3ce502686746163b0a915febe82f4a0b40d05cb690ebbd5`. The VMware Live desktop stayed active for 80 seconds after password login in the same VM configuration with no segfaults in the serial log. SPDX verification confirmed that PulseAudioQt was the only signed archive changed among the 309 embedded packages.

---

## Blockers & Verified Hypotheses

- **2026-12-02 — Remote VPS `2.27.106.95` role:** Disk already expanded (`600 GiB`, `332 GiB` free after mirror deploy). Per user direction, all builds run strictly locally on PC; VPS hosts ONLY the read-only signed TUF repository mirror (`http://2.27.106.95:8080`, `furrbyte-dev-repo.service`, all `309` curated signed `.fur` targets verified `root=v2/targets=v37/snapshot=v37/timestamp=v37`, zero private keys on VPS).
- **2026-12-02 — M3.3 Stage 3 Ownership Audit:** Across 68 Stage 3 manifests (`19,206` paths), only 3 generated caches overlapped (`etc/ld.so.cache`, `var/cache/ldconfig/aux-cache`, `usr/share/info/dir`); 14 setuid/setgid binaries belong strictly to `dbus`, `shadow`, and `util-linux`. `24,645` unchanged Stage 0–2 seed files were explicitly bucketed into 6 `furrbyte-seed-*` packages rather than guessed by mtime.
- **2026-12-02 — M5 AppArmor & `systemd`:** Because M1 `systemd` was built before `libapparmor` (`-APPARMOR`), `ConditionSecurity=apparmor` skipped `furrbyte-apparmor.service`; switched to `ConditionPathExists=/sys/kernel/security/apparmor` and added `signal,` rule for AppArmor ABI 4.0 so `systemd-timesyncd` stops cleanly on `SIGTERM`.
- **2026-12-02 — M8 Btrfs Cross-Subvolume `furpkg` & Initramfs `dm-0`:** Installing packages across mounted Btrfs subvolumes (`@` -> `@home`, `@var-log`) hit `EXDEV` (`os error 18`) on `fs::rename`; fixed via `move_path_exdev_safe()` in `package-manager/libfur/src/tx.rs`. Opening LUKS2 from minimal initramfs without `udev` caused `systemd` to wait on `dev-dm-0.device`; resolved cleanly by mounting all 4 subvolumes in initramfs, normalizing cpio ownership to `0:0` (`chmod -R a-s` + `cpio -R 0:0`), and writing `/etc/udev/rules.d/99-furrbyte-dm.rules` (`SYSTEMD_READY="1"`), achieving a 4.8s boot with `0` failed units.
- **2026-12-02 — M7 Mesa 26.3.1 & glibc 2.43:** Mesa 25.0 conflicted with glibc 2.43 C23 `once_flag`; upgraded to `Mesa 26.3.1` + `wayland 1.24.0` + `wayland-protocols 1.49`, which compiled cleanly alongside `LLVM 19.1.7`, `Xwayland 24.1.6`, and `Qt 6.10.3`.
- **2026-12-02 — M7 KDE build dependencies:** Built and verified signed Kirigami before `ksvg`. Added Qt Multimedia and Qt Speech for `ktextwidgets` and `libsecret` for `kwallet`. Plasma 6.8.4 requires Qt 6.11. Plasma 6.7.6 accepts the existing Qt 6.10.3 and Wayland 1.24.0, so Phase 7.4 targets that release.
- **2026-12-02 — M7/M10 Qt runtime, non-blocking IPC, and GUI Polkit:** The desktop targets Qt 6. The optional Qt 5 `kwayland-integration` plugin is outside the build; the Qt 6 `kwayland` library is verified. Both Qt bridges (`furpkg_bridge.cpp`, `installer_bridge.cpp`) now use non-blocking `QEventLoop` + `QTimer` so KDE Polkit dialogs render without freezing QML, `40-furrbyte-admin.rules` delegates admin auth to `wheel` (`furuser`), and live KDE Polkit auth for both Software Center actions and destructive Qt installer LUKS2+Btrfs installs passed **15/15** in QEMU (`qemu-m10-gui-polkit-install.json` via `systemd --user` session context).

---

## NEXT_ACTION

Developer Alpha RC2 goals are complete. Remaining work belongs to the next **Developer Beta** phase:

1. Expand security auditing from the focused RC2 set (`OpenSSL 3.6.5`, `curl 8.23.0`, `Linux 6.18.66`) to automated full-catalog CVE tracking across all 309 SPDX-2.3 packages.
2. Implement UEFI Secure Boot key enrollment, signed UKI/kernel verification, and optional TPM2 LUKS2 binding.
3. Expand hardware enablement tests (physical bare-metal UEFI USB boot, Wi-Fi firmware, Nvidia/AMD desktop GPUs) and plan full Stage 1-4 clean bootstrap rebuild verification for Beta.

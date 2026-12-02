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
| **M7** | KDE Plasma 6 Wayland, Core Apps, Browser & Kirigami `furpkg` GUI | **RUNNING** | M6 | SDDM -> Plasma Wayland as `furuser`, apps, browser, Furrbyte branding, Kirigami `furpkg` GUI over `libfur` | Phase 7.1–7.3 **PASS** (`LLVM 19.1.7`, `Mesa 26.3.1`, `Wayland 1.24.0`, `Xwayland 24.1.6`, `PipeWire 1.4.0`, `WirePlumber 0.5.8`, `Polkit 126`, `PAM 1.7.0`, `Qt 6.10.3`). Phase 7.4 is building KF6 6.32.0, followed by Plasma 6.7.6, SDDM 0.21.0 and apps. Graphical QEMU verification is pending. |
| **M8** | Rust Installer Backend + Qt/QML UI + LUKS2/Btrfs | **PASS (Core E2E)** | M6 (re-verify w/ M7) | Install to explicit virtual disk (verified serial/size), detach media, LUKS2 unlock, Btrfs subvols, security & live VPS TUF | `ADR-0011`, `installer/` offline build+tests (`2/2`, `226321f9...`), `libfur` EXDEV cross-mount fix (`9/9`), `qemu-m8-m9-e2e.json` (**14/14 PASS**: guardrails, dry-run, GPT+ESP+LUKS2+Btrfs `@`/`@home`/`@var-log`/`@snapshots`, 89 `.fur` pkgs, detached wrong/right LUKS2 unlock, 4.8s boot, `0` failed units, live VPS TUF sync, reboot + `furuser` login) |
| **M9** | UEFI Live ISO & Recovery Scenario | **PASS (Core E2E)** | M8 (re-pack w/ M7) | Bootable UEFI Live ISO (SquashFS+Zstd + OverlayFS + recovery menu) -> M8 install -> detached encrypted boot; clean identity & 0 dev secrets | `build/scripts/build-live-iso.py`, GNU `xorriso 1.5.6.pl02`, `furrbyte-alpha-m56-live-x86_64.iso` (`3154 MiB`, `beaa735b...`), `tests/boot/verify_m8_m9_live_install.py` (**14/14 PASS**) |
| **M10** | First Developer Alpha End-to-End Verification | **TODO** | M7 + M9 final ISO | Full 9-step QEMU cycle with KDE Plasma 6 Live ISO + SBOM + upstream security audit + reproducibility measurements | Pending M7 KDE Plasma 6 completion & final graphical Live ISO re-pack |

---

## Active Long-Running Processes

- **Local PC (`furrbyte-builder` WSL2):** Phase 7.4 builds in `$WS/work/rootfs-m7-builder` (16 jobs). The resumable script is `$WS/build/build-m7-phase-7.4.sh`, and the latest run is logged in `$WS/logs/m7/phase-7.4-resume-16.log`. KWin 6.7.6 passed `.fur` signature verification in `phase-7.4-resume-13.log`. Signed packages and the additional source manifest are in `$WS/artifacts/m7/`.
- **Graphical rootfs staging:** `$WS/work/rootfs-m7-packaged` is a separate copy of the M5/M6 base. `phase-7.4-rootfs-packages.txt` records the first 136 signed M7 packages installed there. The assembly log confirms success, with Polkit installed separately to retain the audited `pkexec` mode.
- **Native applications:** Built the Kirigami software center, installer UI and browser and launched them with the Qt offscreen platform. See `$WS/logs/m7/phase-7.4-native-app-smoke.log`. Browser and software center sources are in `f1643a7`.
- **QEMU and installer verification:** The M7 verifier rejected the console-only M5/M6 image and saved the failure report in `$WS/logs/m7/qemu-m7-baseline-negative.json`. QMP screen capture and PNG encoding were tested independently. The installer built offline and passed its two Rust tests. Offline systemd configuration created the graphical target, SDDM alias and audio user-unit links in a disposable root. The Stage 4 image recipe produced a GPT fixture with a verified SHA-256 using the new output path and kernel options. The graphical installation path still needs a full QEMU run.
- **M8/M9 regression:** The existing console Live ISO passed all 14 install, detached boot, and signed repository checks again with the updated verifier. See `$WS/logs/m7/qemu-m8-m9-core-regression.json`. For the graphical ISO, the verifier accepts `--screenshots-dir` to require reproducible Plasma Wayland sessions before and after the install.

---

## Blockers & Verified Hypotheses

- **2026-12-02 — Remote VPS `2.27.106.95` role:** Disk already expanded (`600 GiB`, `334 GiB` free). Per user direction, all builds run strictly locally on PC; VPS hosts ONLY the read-only signed TUF repository mirror (`http://2.27.106.95:8080`, `furrbyte-dev-repo.service`, 34 signed `.fur` targets verified `root=v2/targets=v35`, zero private keys on VPS).
- **2026-12-02 — M3.3 Stage 3 Ownership Audit:** Across 68 Stage 3 manifests (`19,206` paths), only 3 generated caches overlapped (`etc/ld.so.cache`, `var/cache/ldconfig/aux-cache`, `usr/share/info/dir`); 14 setuid/setgid binaries belong strictly to `dbus`, `shadow`, and `util-linux`. `24,645` unchanged Stage 0–2 seed files were explicitly bucketed into 6 `furrbyte-seed-*` packages rather than guessed by mtime.
- **2026-12-02 — M5 AppArmor & `systemd`:** Because M1 `systemd` was built before `libapparmor` (`-APPARMOR`), `ConditionSecurity=apparmor` skipped `furrbyte-apparmor.service`; switched to `ConditionPathExists=/sys/kernel/security/apparmor` and added `signal,` rule for AppArmor ABI 4.0 so `systemd-timesyncd` stops cleanly on `SIGTERM`.
- **2026-12-02 — M8 Btrfs Cross-Subvolume `furpkg` & Initramfs `dm-0`:** Installing packages across mounted Btrfs subvolumes (`@` -> `@home`, `@var-log`) hit `EXDEV` (`os error 18`) on `fs::rename`; fixed via `move_path_exdev_safe()` in `package-manager/libfur/src/tx.rs`. Opening LUKS2 from minimal initramfs without `udev` caused `systemd` to wait on `dev-dm-0.device`; resolved cleanly by mounting all 4 subvolumes in initramfs, normalizing cpio ownership to `0:0` (`chmod -R a-s` + `cpio -R 0:0`), and writing `/etc/udev/rules.d/99-furrbyte-dm.rules` (`SYSTEMD_READY="1"`), achieving a 4.8s boot with `0` failed units.
- **2026-12-02 — M7 Mesa 26.3.1 & glibc 2.43:** Mesa 25.0 conflicted with glibc 2.43 C23 `once_flag`; upgraded to `Mesa 26.3.1` + `wayland 1.24.0` + `wayland-protocols 1.49`, which compiled cleanly alongside `LLVM 19.1.7`, `Xwayland 24.1.6`, and `Qt 6.10.3`.
- **2026-12-02 — M7 KDE build dependencies:** Built and verified signed Kirigami before `ksvg`. Added Qt Multimedia and Qt Speech for `ktextwidgets` and `libsecret` for `kwallet`. Plasma 6.8.4 requires Qt 6.11. Plasma 6.7.6 accepts the existing Qt 6.10.3 and Wayland 1.24.0, so Phase 7.4 targets that release.
- **2026-12-02 — M7 Qt runtime and unprivileged GUI:** The desktop targets Qt 6. The optional Qt 5 `kwayland-integration` plugin is outside the build; the Qt 6 `kwayland` library is verified. The software center uses a dedicated argument-free Polkit listing helper for active users when SQLite denies its direct query. The installer reads the disk passphrase over stdin, requires a live initramfs before formatting, and has a desktop launcher. Both Qt apps built and their helper or desktop-entry installation checks passed. Graphical authorization is pending QEMU verification.

---

## NEXT_ACTION

1. **Finish M7 Phase 7.4 locally:** Check the latest `phase-7.4-resume-*.log`. Resume with `bash "$WS/build/build-m7-phase-7.4.sh"` after resolving the first failed package, if any. Complete Plasma 6.7.6, SDDM, the KDE apps and Furrbyte application packages. Run `$WS/build/assemble-m7-image.py` with the successful build log to install the remaining archives into `rootfs-m7-packaged`, enable SDDM and PipeWire offline, and generate the graphical image.
2. **Verify M7 in QEMU with VirtIO GPU:** Boot graphical SDDM -> Plasma 6 Wayland as `furuser`, capture QMP screenshots, test Konsole/Dolphin/Kate/System Settings/PipeWire/network/lock-unlock/logout-reboot and `furrbyte-pkg-gui` + `pkexec`.
3. **Publish final Developer Alpha signed TUF repo locally -> VPS `http://2.27.106.95:8080`.**
4. **Re-pack final M9/M10 UEFI Live ISO with KDE Plasma 6 and execute full 9-step M10 Developer Alpha E2E verification + SBOM + security advisory check + reproducibility report.**

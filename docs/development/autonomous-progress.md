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
| **M7** | KDE Plasma 6 Wayland, Core Apps, Browser & Kirigami `furpkg` GUI | **RUNNING** | M6 | SDDM -> Plasma Wayland as `furuser`, apps, browser, Furrbyte branding, Kirigami `furpkg` GUI over `libfur` | 164 upstream sources pinned locally (`sources-m7/`, `sources-m7-kde/`); local PC Phase 7.1–7.3 build active (`Wayland`/`PipeWire`/`PAM`/`Polkit`/`LLVM 19.1.7`/`Mesa 25.0.0`/`Xwayland`/`Qt 6.10.3`); `package-manager/gui/` implemented |
| **M8** | Rust Installer Backend + Qt/QML UI + LUKS2/Btrfs | **RUNNING** | M7 | Install to explicit virtual disk (verified serial/size), detach media, LUKS2 unlock, KDE + `furpkg` | `ADR-0011`, `installer/` Rust backend compiled & unit-tested offline (`2/2`, `166351d4...`), unified initramfs (`build-initramfs.sh`) & Qt/QML UI (`installer/ui/`) staged; full QEMU disk install pending M7 |
| **M9** | UEFI Live ISO & Recovery Scenario | **TODO** | M8 | Bootable Live ISO -> live KDE -> M8 install -> installed boot; clean identity & zero dev secrets | — |
| **M10** | First Developer Alpha End-to-End Verification | **TODO** | M9 | Full 9-step QEMU cycle + SBOM + upstream security audit + reproducibility measurements | — |

---

## Active Long-Running Processes

- **Local PC (`furrbyte-builder` WSL2):** Building M7 Phase 7.1–7.3 native `.fur` packages (`Wayland`, `libdrm`, `PipeWire`, `WirePlumber`, `PAM`, `Polkit`, `X11/XCB`, `LLVM 19.1.7`, `Mesa 25.0.0`, `Xwayland`, `Qt 6.10.3`) inside isolated `$WS/work/rootfs-m7-builder`.

---

## Blockers & Verified Hypotheses

- **2026-12-02 — Remote VPS `2.27.106.95` role:** Disk already expanded (`600 GiB`, `334 GiB` free). Per user direction, all builds run strictly locally on PC; VPS hosts ONLY the read-only signed TUF repository mirror (`http://2.27.106.95:8080`, `furrbyte-dev-repo.service`, zero private keys on VPS).
- **2026-12-02 — M3.3 Stage 3 Ownership Audit:** Across 68 Stage 3 manifests (`19,206` paths), only 3 generated caches overlapped (`etc/ld.so.cache`, `var/cache/ldconfig/aux-cache`, `usr/share/info/dir`); 14 setuid/setgid binaries belong strictly to `dbus`, `shadow`, and `util-linux`. `24,645` unchanged Stage 0–2 seed files were explicitly bucketed into 6 `furrbyte-seed-*` packages rather than guessed by mtime.
- **2026-12-02 — M5 AppArmor & `systemd`:** Because M1 `systemd` was built before `libapparmor` (`-APPARMOR`), `ConditionSecurity=apparmor` skipped `furrbyte-apparmor.service`; switched to `ConditionPathExists=/sys/kernel/security/apparmor` and added `signal,` rule for AppArmor ABI 4.0 so `systemd-timesyncd` stops cleanly on `SIGTERM`.

---

## NEXT_ACTION

1. **Publish M5+M6 `.fur` packages** locally via `furrepo` and mirror signed public repo to `http://2.27.106.95:8080`.
2. **Commit & push M5 + M6** (`Security Core` + `Networking & Privacy Profiles` + `libfur` ArchiveLimits) to `origin/main`.
3. **Complete M7 locally:** Finish Phase 7.1–7.3 (`LLVM`/`Mesa`/`Qt 6.10.3`), build Phase 7.4 (`KDE Frameworks 6.32.0`, `Plasma 6.8.4`, `SDDM 0.21.0`, `Konsole`, `Dolphin`, `Kate`, browser, Furrbyte branding, `furrbyte-pkg-gui`), assemble graphical image, and verify SDDM -> Plasma Wayland as `furuser` in QEMU with screenshots.
4. **Execute M8 (LUKS2+Btrfs QEMU virtual disk install) -> M9 (UEFI Live ISO) -> M10 (Full 9-step Developer Alpha E2E verification + SBOM + advisories + reproducibility report).**

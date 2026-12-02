# Furrbyte Linux — Autonomous Development Progress (`M3`–`M10`)

**Repository:** `https://github.com/Furrbyte/FurrbyteOS`  
**Starting Checkpoint:** `698b5b6` (`origin/main`)  
**Last Updated:** 2026-12-02  
**Primary Local Builder:** WSL2 Debian 13 `furrbyte-builder` (`furbuild`, `20 vCPU`, `32 GiB RAM`, `/home/furbuild/furrbyte-workspace`, `79 GiB` free)  
**Secondary Remote Builder:** `root@2.27.106.95` (`theresa-x9htjs`, Debian 13 `6.12.43+deb13-amd64`, `32 vCPU`, `62 GiB RAM`, `/dev/sda1` XFS already expanded to `600 GiB` / `334 GiB` free, `/dev/kvm` available; user files under `/root/` untouched)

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
| **M2-EXT** | Expandable Recipe Catalog & DAG (`furrbyte_build`) | **RUNNING** | M2-MVP, M3.0 | Multi-package types + DAG resolver + `.fur` handoff via `furpkg pack` | Next active stage alongside M3.3 |
| **M3.0** | First Local `furpkg` + `libfur` (`.fur` v1, SQLite + WAL FS tx) | **PASS** | M2-MVP | `pack`/`inspect`/`verify`/`init`/`install`/`list`/`info`/`verify-installed`/`remove`/`recover` + `gzip` local & Furrbyte QEMU + negative tests + 2-pack compare | `3d2a01f`, `ADR-0008`, `libfur` tests, `67/67` pytest, QEMU `qemu-m3-e2e.json` PASS |
| **M3.1** | Dependencies, Non-SemVer Versions, Config Preservation, Triggers | **PASS** | M3.0 | Version/revision comparator, deterministic planner, conflicts, reverse-dep protection, config preservation, declarative triggers | `3d2a01f`, verified in `libfur` + QEMU (`M31_DEPS_AND_PROTECTION_OK=1`) |
| **M3.2** | Transactional Upgrades & Fault-Injection Crash Recovery | **PASS** | M3.1 | Upgrade planner, multi-point fault injection + `recover`, concurrent lock test, 2-version package upgrade | `3d2a01f`, verified in `libfur` + QEMU (`M32_UPGRADE_CONFIG_RECOVER_OK=1`) |
| **M3.3** | Base System Assembled from Verified `.fur` Packages | **RUNNING** | M3.2, M2-EXT | New rootfs built from `.fur` with tracked ownership, booted in QEMU with live `furpkg` ops | Starting Stage 3 ownership audit + `.fur` base assembly |
| **M4** | Local Signed TUF Repository (`furrepo` + client) | **PASS** | M3.2 | Ed25519 TUF (`root`/`targets`/`snapshot`/`timestamp`), dev keys outside Git, client fetch/install/upgrade + negative & key-rotation tests | `ADR-0009`, `libfur` `9/9` Rust tests (6 TUF attacks + root rotation), `furpkg` (`f4eeab02...`), `furrepo` (`ce2c7dc1...`), loopback HTTP E2E & live QEMU `qemu-m4-tuf.json` PASS |
| **M5** | Security Core (MAC AppArmor, Firewall, Service Hardening, LUKS2 kernel) | **TODO** | M3.3, M4 | AppArmor policies verified blocking forbidden actions while normal services & `furpkg` pass | — |
| **M6** | Networking (NetworkManager, DNS, CA certs, NTP) & Privacy Profiles | **TODO** | M5 | DHCP/DNS/HTTPS + verified `Everyday`, `Privacy`, `Isolated` profiles | — |
| **M7** | KDE Plasma 6 Wayland, Core Apps, Browser & Kirigami `furpkg` GUI | **TODO** | M6 | SDDM -> Plasma Wayland as `furuser`, apps, browser, Furrbyte branding, Kirigami `furpkg` GUI over `libfur` | — |
| **M8** | Rust Installer Backend + Qt/QML UI + LUKS2/Btrfs | **TODO** | M7 | Install to explicit virtual disk (verified serial/size), detach media, LUKS2 unlock, KDE + `furpkg` | — |
| **M9** | UEFI Live ISO & Recovery Scenario | **TODO** | M8 | Bootable Live ISO -> live KDE -> M8 install -> installed boot; clean identity & zero dev secrets | — |
| **M10** | First Developer Alpha End-to-End Verification | **TODO** | M9 | Full 9-step QEMU cycle + SBOM + upstream security audit + reproducibility measurements | — |

---

## Active Long-Running Processes

- None currently running.

---

## Blockers & Verified Hypotheses

- **2026-12-02 — Remote VPS `2.27.106.95` disk expansion check:** Verified via `lsblk -b` (`sda` = `644,245,094,400` B, `sda1` = `644,244,028,928` B) and `xfs_info /` (`157,286,139` × `4096` B = `600 GiB`, `334 GiB` available). Partition and XFS filesystem are already fully expanded; no resize action required.

---

## NEXT_ACTION

1. **M2-EXT:** Add multi-type package recipes (`packages/core/zlib/`, `packages/core/xz/`, `packages/core/bzip2/` alongside `packages/core/gzip/`) and package-level DAG dependency resolution + cycle/missing-dep reporting in `furrbyte_build` (`resolve-package-dag` / `build-packages`), verifying real builds & `.fur` packing through the M2 offline pipeline.
2. **M3.3:** Audit Stage 3 per-package file ownership (`manifests/stage3/files/*.files.json`), assemble a complete verified `.fur` package set (explicitly separating base packages, `furpkg`/`furrepo`, kernel/modules, Furrbyte config, and generated caches), construct a fresh rootfs purely via `furpkg install --root <new-rootfs>`, generate a bootable UEFI disk image `furrbyte-m33-x86_64.img`, boot in QEMU, and verify live `furpkg` operations inside the `.fur`-assembled OS.
3. Proceed sequentially to **M5** (AppArmor MAC + firewall + systemd hardening + LUKS2 kernel options) and **M6** (NetworkManager + DNS + CA certs + Everyday/Privacy/Isolated profiles), leveraging `2.27.106.95` (`32 vCPU / 62 GiB RAM / 334 GiB free`) for heavy M7 KDE Plasma 6 / Qt 6 builds.

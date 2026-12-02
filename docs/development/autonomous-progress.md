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
| **M2-EXT** | Expandable Recipe Catalog & DAG (`furrbyte_build`) | **TODO** | M2-MVP, M3.0 | Multi-package types + DAG resolver + `.fur` handoff via `furpkg pack` | — |
| **M3.0** | First Local `furpkg` + `libfur` (`.fur` v1, SQLite + WAL FS tx) | **PASS** | M2-MVP | `pack`/`inspect`/`verify`/`init`/`install`/`list`/`info`/`verify-installed`/`remove`/`recover` + `gzip` local & Furrbyte QEMU + negative tests + 2-pack compare | `ADR-0008`, `libfur` `8/8` Rust tests, `67/67` pytest, `furpkg` ELF `9b2b7de9...`, `gzip` 2-pack identical `7cb4807b...`, QEMU `qemu-m3-e2e.json` PASS |
| **M3.1** | Dependencies, Non-SemVer Versions, Config Preservation, Triggers | **PASS** | M3.0 | Version/revision comparator, deterministic planner, conflicts, reverse-dep protection, config preservation, declarative triggers | Verified in `libfur` tests + live Furrbyte QEMU (`M31_DEPS_AND_PROTECTION_OK=1`) |
| **M3.2** | Transactional Upgrades & Fault-Injection Crash Recovery | **PASS** | M3.1 | Upgrade planner, multi-point fault injection + `recover`, concurrent lock test, 2-version package upgrade | Verified in `libfur` (4 fault points + lock busy) + live Furrbyte QEMU (`M32_UPGRADE_CONFIG_RECOVER_OK=1`, `.furnew` preserved) |
| **M3.3** | Base System Assembled from Verified `.fur` Packages | **TODO** | M3.2, M2-EXT | New rootfs built from `.fur` with tracked ownership, booted in QEMU with live `furpkg` ops | — |
| **M4** | Local Signed TUF Repository (`furrepo` + client) | **RUNNING** | M3.2 | Ed25519 TUF (`root`/`targets`/`snapshot`/`timestamp`), dev keys outside Git, client fetch/install/upgrade + negative & key-rotation tests | Designing `ADR-0009` + implementing `furrepo` & `libfur::tuf_repo` |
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

1. Evaluate compatible Rust TUF v1.0 crates (`tuf` / `olpc-cjson` + `ed25519-dalek`), document exact TUF protocol & dependency choices in `ADR-0009`.
2. Implement `furrepo` CLI + `libfur` TUF v1.0 publisher/verifier (`root`, `targets`, `snapshot`, `timestamp`, Ed25519 signatures, monotonic versions, controllable test clock expiration, atomic publish, root key rotation) and `furpkg repo` client commands (`repo-add`, `repo-sync`, `repo-search`, `repo-install`).
3. Verify M4 end-to-end locally over loopback HTTP and inside live Furrbyte QEMU (plus negative attacks: bad signature, tampered payload, expired metadata, rollback version, mixed snapshot/targets, incomplete publication, and root key rotation), commit, and push to `origin/main`.
4. Proceed to M2-EXT + M3.3 (assembling a new bootable Furrbyte rootfs from verified `.fur` packages), then M5–M10.

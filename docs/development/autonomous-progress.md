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
| **M2-EXT** | Expandable Recipe Catalog & DAG (`furrbyte_build`) | **PASS** | M2-MVP, M3.0 | Multi-package types (`gzip`, `zlib`, `bzip2`, `xz`) + DAG resolver (`package-dag`) + `.fur` handoff via `furpkg pack` | `packages/core/{zlib,bzip2,xz}/`, `m2_builder.py` DAG + shared-lib verifier, 4 offline M2 `.fur` builds PASS, `68/68` pytest |
| **M3.0** | First Local `furpkg` + `libfur` (`.fur` v1, SQLite + WAL FS tx) | **PASS** | M2-MVP | `pack`/`inspect`/`verify`/`init`/`install`/`list`/`info`/`verify-installed`/`remove`/`recover` + `gzip` local & Furrbyte QEMU + negative tests + 2-pack compare | `3d2a01f`, `ADR-0008`, `libfur` tests, `67/67` pytest, QEMU `qemu-m3-e2e.json` PASS |
| **M3.1** | Dependencies, Non-SemVer Versions, Config Preservation, Triggers | **PASS** | M3.0 | Version/revision comparator, deterministic planner, conflicts, reverse-dep protection, config preservation, declarative triggers | `3d2a01f`, verified in `libfur` + QEMU (`M31_DEPS_AND_PROTECTION_OK=1`) |
| **M3.2** | Transactional Upgrades & Fault-Injection Crash Recovery | **PASS** | M3.1 | Upgrade planner, multi-point fault injection + `recover`, concurrent lock test, 2-version package upgrade | `3d2a01f`, verified in `libfur` + QEMU (`M32_UPGRADE_CONFIG_RECOVER_OK=1`) |
| **M3.3** | Base System Assembled from Verified `.fur` Packages | **PASS** | M3.2, M2-EXT | 64 signed `.fur` packages installed into fresh rootfs (`furrbyte-m33-x86_64.img`, SHA-256 `975dff3a...`), booted 10/10 in QEMU with live `furpkg` & TUF HTTP ops | `build/scripts/assemble-packaged-rootfs.py`, `qemu-m33-boot.json` (`10/10`), `qemu-m33-live-pkg.json` (`BASE_PACKAGE_COUNT=64`, `M33_LIVE_PACKAGED_OS_VERIFIED=1`) |
| **M4** | Local Signed TUF Repository (`furrepo` + client) | **PASS** | M3.2 | Ed25519 TUF (`root`/`targets`/`snapshot`/`timestamp`), dev keys outside Git, client fetch/install/upgrade + negative & key-rotation tests | `27ae2c7`, `ADR-0009`, `libfur` `9/9` Rust tests (6 TUF attacks + root rotation), `furpkg` (`f4eeab02...`), `furrepo` (`ce2c7dc1...`), loopback HTTP E2E & live QEMU `qemu-m4-tuf.json` PASS |
| **M5** | Security Core (MAC AppArmor, Firewall, Service Hardening, LUKS2 kernel) | **RUNNING** | M3.3, M4 | AppArmor policies verified blocking forbidden actions while normal services & `furpkg` pass | Linux `6.18.10-furrbyte-alpha` kernel build active (`alpha-x86_64.config`, `ADR-0010`); pinning `nftables`, `apparmor`, `cryptsetup`, `btrfs-progs` next |
| **M6** | Networking (NetworkManager, DNS, CA certs, NTP) & Privacy Profiles | **TODO** | M5 | DHCP/DNS/HTTPS + verified `Everyday`, `Privacy`, `Isolated` profiles | — |
| **M7** | KDE Plasma 6 Wayland, Core Apps, Browser & Kirigami `furpkg` GUI | **TODO** | M6 | SDDM -> Plasma Wayland as `furuser`, apps, browser, Furrbyte branding, Kirigami `furpkg` GUI over `libfur` | — |
| **M8** | Rust Installer Backend + Qt/QML UI + LUKS2/Btrfs | **TODO** | M7 | Install to explicit virtual disk (verified serial/size), detach media, LUKS2 unlock, KDE + `furpkg` | — |
| **M9** | UEFI Live ISO & Recovery Scenario | **TODO** | M8 | Bootable Live ISO -> live KDE -> M8 install -> installed boot; clean identity & zero dev secrets | — |
| **M10** | First Developer Alpha End-to-End Verification | **TODO** | M9 | Full 9-step QEMU cycle + SBOM + upstream security audit + reproducibility measurements | — |

---

## Active Long-Running Processes

- Building Linux `6.18.10-furrbyte-alpha` kernel (`system/kernel/alpha-x86_64.config`) inside isolated Furrbyte chroot on WSL2.

---

## Blockers & Verified Hypotheses

- **2026-12-02 — Remote VPS `2.27.106.95` disk expansion check:** Verified via `lsblk -b` (`sda` = `644,245,094,400` B, `sda1` = `644,244,028,928` B) and `xfs_info /` (`157,286,139` × `4096` B = `600 GiB`, `334 GiB` available). Partition and XFS filesystem are already fully expanded; no resize action required.
- **2026-12-02 — M3.3 Stage 3 Ownership Audit:** Across 68 Stage 3 manifests (`19,206` paths), only 3 generated caches overlapped (`etc/ld.so.cache`, `var/cache/ldconfig/aux-cache`, `usr/share/info/dir`); 14 setuid/setgid binaries belong strictly to `dbus`, `shadow`, and `util-linux`. `24,645` unchanged Stage 0–2 seed files were explicitly bucketed into 6 `furrbyte-seed-*` packages rather than guessed by mtime.

---

## NEXT_ACTION

1. **Commit M2-EXT + M3.3** to `origin/main` after rebuilding/re-testing `furpkg` (`ArchiveLimits` update).
2. **M5 (Security Core):** Complete Linux `6.18.10-furrbyte-alpha` kernel `.fur` package, pin & build `libmnl`/`libnftnl`/`nftables`, `apparmor` userspace + enforced AppArmor profiles, `cryptsetup`/`btrfs-progs` + `99-furrbyte-hardening.conf` + systemd service hardening, and verify in QEMU (AppArmor MAC deny/allow test, sysctls, nftables firewall, LUKS2 loopback format/open, 0 failed systemd units).
3. **M6 (Networking & Privacy Profiles):** Pin & build `ca-certificates`, `curl`, and networking stack (`systemd-networkd`/`systemd-resolved`/`systemd-timesyncd` + `NetworkManager`), verify QEMU DHCP/DNS/HTTPS/reconnect/offline + `furrbyte-profile apply everyday|privacy|isolated`.
4. **M7–M10:** Leverage `root@2.27.106.95` (`/srv/furrbyte/`, 32 vCPU / 62 GiB RAM / 334 GiB free) for heavy KDE Plasma 6 / Qt 6 / Mesa builds and TUF dev repo hosting, then build M8 installer, M9 Live ISO, and run M10 full 9-step Developer Alpha QEMU E2E verification.

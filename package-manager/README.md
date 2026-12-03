# Package Manager (`package-manager/`)

**Target Milestones:** M3 (`libfur`, `furpkg`), M4 (`furrepo`), Beta 1 (`furpkg 0.1.0-8`, `furrbyte-pkg-gui 0.1.0-4`)

**Status:** M3.0–M3.2, M4 & `apt`-style HTTPS System Updates with Live Progress Bars Implemented & Tested (`12/12` Rust tests + live `https://repo.furrbyte.org` TUF E2E)

## Workspace Layout

- `Cargo.toml` / `Cargo.lock` — Rust workspace (compiled offline with Furrbyte target `rustc 1.93.1` using external `$WS/cache/cargo-vendor/package-manager`).
- [`libfur/`](libfur/Cargo.toml) — Authoritative Rust library implementing:
  - Experimental `.fur` v1 deterministic Zstandard tar format (`ADR-0008`), `.FURINFO.toml`, canonical `.FURFILES.sha256`, and Ed25519 `.FURSIGN.ed25519` signing/verification.
  - Path normalization, reserved-path blocking (`var/lib/furpkg`), symlink-escape rejection, resource limits, and per-package `PRIVILEGED_PACKAGE_ALLOWLIST` guards (`dbus`, `shadow`, `util-linux`, `polkit`, `linux-pam`, `sudo`, `fuse3`).
  - Non-SemVer version/release comparison (`FurVersion`, `DependencySpec`), deterministic dependency/conflict/reverse-dep planner.
  - Bundled SQLite 3 state store (`state.db`), exclusive `flock`, two-phase write-ahead filesystem transaction journal (`PREPARED` -> `APPLYING` -> `COMMITTED`), config file `.furnew` preservation, live APT-style download/install progress bars, declarative triggers, live-root post-upgrade hooks (`ldconfig`, `depmod` for kernel & NVIDIA modules, ESP kernel + initramfs sync, Flathub remote setup, `systemd-hwdb`, `glib-compile-schemas`, `gtk-update-icon-cache`, `systemctl daemon-reload`, automatic legacy IP -> `https://repo.furrbyte.org` migration), and crash `recover`.
  - TUF client `repo_client_check_updates`, `repo_client_system_upgrade`, `repo_client_install_or_upgrade` supporting `file://`, `http://`, and TLS 1.2+ `https://` (`https://repo.furrbyte.org`, up to 1 GiB targets) with cache digest validation and root rotation.
- [`furpkg/`](furpkg/Cargo.toml) — `apt`-style & transactional CLI (`update`, `upgrade` [--with-new/--dry-run], `full-upgrade`, `search`, `install` `<pkg-or-archive>`, `remove`, `list`, `info`, `verify-installed`, `recover`, `pack`, `inspect`, `verify`, `init`, `keygen`, `repo-add`, `repo-sync`, `repo-search`, `repo-install`). Omitting `--root` defaults safely to `/` on live systems (using `run0 furpkg ...` / `pkexec`) while explicit `--root /` preserves `--allow-live-root` fail-closed guards.
- [`furrepo/`](furrepo/Cargo.toml) — TUF v1.0.31 signed repository publisher/verifier (`init`, `add`, `verify`, `rotate-root`, see [`ADR-0009`](../docs/architecture/design-decisions/ADR-0009-tuf-signed-repository-and-furrepo.md)).
- [`gui/`](gui/CMakeLists.txt) — Furrbyte Software Center Qt6/Kirigami frontend (`furrbyte-pkg-gui 0.1.0-4`) with **Check Updates**, **Update System**, and TUF package install/verify/remove actions via PolicyKit (`furrbyte-pkg-helper`).

## Quick Usage (Installed / Live Furrbyte)

```bash
sudo furpkg update                      # Sync signed HTTPS TUF mirror & list available updates
sudo furpkg upgrade                     # Upgrade outdated OS packages
furpkg search nvidia                    # Search available packages in synced repo
sudo furpkg install htop btop fastfetch # Fetch, TUF-verify, and install from repo
sudo furpkg install nvidia-open         # Install NVIDIA open kernel modules + userspace (RTX 20/30/40/50)
sudo furpkg install furrbyte-amneziawg  # Install Furrbyte AmneziaWG desktop VPN client
```

See [`ADR-0008`](../docs/architecture/design-decisions/ADR-0008-furpkg-format-state-store-and-fs-transactions.md) and [`docs/packaging/package-format.md`](../docs/packaging/package-format.md).

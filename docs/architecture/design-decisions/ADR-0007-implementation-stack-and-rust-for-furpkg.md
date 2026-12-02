# ADR-0007: Implementation Stack and Rust for `furpkg`

- **Status:** Accepted (Core Stack & Rust `1.93.1` Toolchain); Downstream Sub-Decisions Open (`SQLite` FS transaction protocol, KDE GUI IPC, installer backend)
- **Date:** 2026-12-02
- **Milestone:** M2 / M3 — Build Infrastructure & `furpkg`

---

## Context

Furrbyte Linux (`Furrbyte/FurrbyteOS`) completed Milestone M1 (Bootstrap) using:
- `furrbyte_build` (`build/engine/furrbyte_build/`) implemented in pure Python 3.11+ standard library, and
- Bash build recipes (`bootstrap/recipes/`) executing GCC, Binutils, glibc, Linux, systemd, and GRUB upstream builds.

Earlier design specifications (`docs/packaging/*.md` and `README.md`) defined `.fur` Zstandard archives, Ed25519 signed repositories, `furpkg`, `libfur`, and `furrepo`, while leaving the implementation language open under Unresolved Question Q4 (`docs/architecture/unresolved-questions.md`).

During M2 infrastructure execution, the minimal `furrbyte_build` M2 package pipeline (`gzip 1.14`) and the offline target Rust `1.93.1` bootstrap toolchain (`stage0 1.92.0`, `Cargo.lock` + `cargo vendor`, offline `--frozen --offline` compilation, live QEMU execution) were implemented and verified. Accordingly, the core language and toolchain decisions below are now **Accepted**; `furpkg`, `libfur`, `furrepo`, graphical software management, and the installer remain **Planned** for M3–M8, and the downstream persistence/UI/installer design sub-decisions explicitly remain **Proposed / Open**.

---

## Decision Summary

### 1. Target Component Stack

| Component | Stack / Policy | Decision State | Responsibility | Current Implementation State |
| --- | --- | --- | --- | --- |
| **`furpkg`** (package manager CLI) | **Rust (`1.93.1+`)** | **Accepted** | Installation, removal, upgrades, dependency resolution, cryptographic & file verification | Planned (M3) |
| **`libfur`** (shared package library) | **Rust (`1.93.1+`)** | **Accepted** | Single authoritative implementation of `.fur` format parsing, version comparison rules, and package operations | Planned (M3) |
| **`furrepo`** (repository tooling) | **Rust** (via `libfur`) | **Accepted** | Generating and verifying Ed25519-signed repository metadata | Planned (M4) |
| **`furrbyte_build`** (build orchestrator) | **Python 3** (keep existing) | **Accepted** | Driving builds, DAG ordering, M2 cache, manifests, and verification logs | Implemented & Tested (`M1` + M2 minimal `gzip`) |
| **Build recipes** | **Bash + declarative TOML metadata** | **Accepted** | Upstream configure/compile/install build instructions (`packages/<layer>/<pkg>/recipe.toml` + `build.sh`) | Implemented & Tested (`M1` bootstrap + `packages/core/gzip/`) |
| **Rust target toolchain bootstrap** | **`rustc 1.93.1` + `cargo 1.93.1` via pinned `stage0 1.92.0`** | **Accepted** | Target Rust compiler & vendored offline `--frozen --offline` builds | Implemented & Tested (`rust-sources.lock` + `tests/rust-smoke/` in QEMU) |
| **Graphical software manager** | **Qt 6 / QML / Kirigami** + thin C++ layer + Rust backend | **Proposed (IPC/escalation Open)** | Graphical UI displaying plans, progress, and results | Planned (M7+) |
| **Graphical installer** | **Qt 6 / QML** UI + system backend (**Rust candidate**) | **Proposed (Backend/IPC Open)** | User option selection and execution of a verified installation plan | Planned (M8) |
| **Welcome / Furrbyte settings** | **Qt 6 / QML / Kirigami** | **Proposed** | First-run welcome screen, settings, and system status view | Planned (M7+) |
| **Installed package database** | **SQLite** *(proposed)* | **Proposed (FS transaction protocol Open)** | Tracking installed packages, versions, file ownership, dependencies, and operation outcomes | Planned (M3) |

### 2. Why Rust for `furpkg` / `libfur` / `furrepo`

The package manager parses untrusted or external archives and metadata, checks dependency constraints, mutates live system files, and must recover cleanly from interrupted operations.

- Safe Rust enforces ownership and borrowing rules at compile time, eliminating entire classes of memory-corruption bugs during archive parsing and state handling.
- **Explicit caveat:** Rust does **not** automatically make a package manager secure. Logic bugs (flawed signature verification, deleting wrong system paths, dependency solver errors), any `unsafe` blocks, C FFI boundaries, and third-party crates remain critical risk surfaces requiring strict review, auditing, and testing.
- **Boundary of responsibilities:**
  - **Rust** owns package verification, solver logic, and system state mutations.
  - **GUI clients** present the operation plan and outcome and invoke the exact same backend semantics as the CLI (`libfur`).
  - **Build infrastructure** prepares `.fur` packages from source recipes.
  - Package version rules, verification logic, and install semantics must live in one shared implementation (`libfur`) rather than being re-implemented independently in both Python and Rust.

### 3. Why Keep `furrbyte_build` on Python 3

- `furrbyte_build` is already implemented, tested, and proven across M1 (stages 0–4), handling manifests, input verification, sandbox invocation, and structured logs.
- Actual CPU-heavy compilation work is executed by C/C++/upstream build tools (`gcc`, `make`, `ninja`, `meson`, etc.), not by Python.
- Keeping build orchestration in Python does **not** couple the target OS package manager (`furpkg`) to a Python runtime — the current repository language split reflects M1 bootstrap tooling rather than target runtime architecture.

### 4. KDE / Qt Integration Strategy

- **UI layer:** QML / Qt Quick / Kirigami for windows, package lists, status views, and user workflows.
- **Bridge layer:** Thin C++ Qt integration layer kept minimal.
- **Backend:** Rust package backend shared with the `furpkg` CLI.
- **Sequencing:** Deliver a hardened CLI first; specify the GUI IPC protocol and privilege-escalation mechanism when building the desktop client rather than introducing a permanent privileged background daemon prematurely.

### 5. Rust Compiler Bootstrap & Supply-Chain Plan (Implemented & Verified for M2 -> M3)

Introducing Rust adds a dedicated compiler bootstrap requirement after M1:

- Standard `rustc` builds start from an existing prebuilt `stage0` compiler. Completely eliminating any prebuilt `stage0` seed binary is a separate, much harder problem and is **not** currently a Furrbyte project requirement.
- **Verified M2 Workflow (`bootstrap/manifests/rust-sources.lock` + `bootstrap/recipes/rust-toolchain/`):**
  1. Complete and lock the M1 base LFS system (achieved in M1; snapshot preserved at `$WS/artifacts/checkpoints/m1-final-baseline/`).
  2. Pin and verify (`verify-sources --verify-signatures`, `6/6 PASS`) `curl 8.18.0`, `cmake 4.2.3`, `rustc 1.93.1-src`, and `stage0 1.92.0` (`rustc`, `rust-std`, `cargo`) against public keys in `bootstrap/manifests/keyrings/rust-toolchain.asc`.
  3. Build `curl`, `cmake`, and native `rustc 1.93.1` + `cargo 1.93.1` offline (`unshare --net`) inside an isolated Stage 3 work rootfs into `/opt/rustc-1.93.1`, linked cleanly against Furrbyte target `/lib64/ld-linux-x86-64.so.2` and target `/usr/lib/*` DSOs.
  4. Resolve external crate dependencies in a separate explicit fetch step (`cargo vendor`), archive `Cargo.lock` in Git while keeping `vendor/` strictly in external workspace cache (`$WS/cache/cargo-vendor/`), and compile binaries strictly offline (`cargo build --release --frozen --offline` under `unshare --net`).
  5. Verified end-to-end with [`tests/rust-smoke/`](../../../tests/rust-smoke/Cargo.toml) (`crc32fast 1.5.6`, `cfg-if 1.0.5`), producing `furrbyte-rust-smoke` verified via `readelf`/`ld-linux` and executed cleanly as unprivileged `furuser` in live Furrbyte QEMU (`FURRBYTE_RUST_SMOKE_OK os=furrbyte threads=4 sum=10000 crc32=a82763ec`, `rc=0`).

### 6. Still Open / Proposed Sub-Decisions (Before M3–M8 Implementation)

- **Installed State DB (`SQLite`) & Filesystem Atomicity:** SQLite is proposed for installed package state (versions, file ownership, dependencies, operation journal). SQLite's atomic commit mechanism guarantees consistency of the **database file only** — it does **not** make replacement or removal of target filesystem files atomic. A dedicated filesystem transaction protocol (pre-flight staging, atomic swap/rename, sync points, journal crash recovery, and M5/M8 Btrfs snapshot integration where applicable) remains **Open** for M3 specification.
- **KDE / Qt GUI IPC & Privilege Model:** Exact IPC contract and unprivileged/privileged boundary between Qt 6/Kirigami clients and the Rust `libfur` backend remain **Open** until M7.
- **Installer System Backend Language:** Rust candidate backed by `libfur` vs minimal scripted system orchestration remains **Open** until M8.

---

## Consequences

- Resolves Unresolved Question Q4 cleanly ahead of M3: `libfur`, `furpkg`, and `furrepo` will be built in Rust using Furrbyte's verified `rustc 1.93.1` / `cargo 1.93.1` + `Cargo.lock`/`cargo vendor` offline toolchain, while `furrbyte_build` remains on Python 3 + Bash/TOML recipes.
- Establishes an audited, offline-capable, reproducible bridge from M1/M2 build orchestration directly into M3 `furpkg` development without rewriting existing build tooling.
- Explicitly leaves SQLite-to-filesystem transaction recovery, desktop GUI IPC, and M8 installer backend details open for dedicated M3/M7/M8 design records rather than hardening untested assumptions prematurely.

## Security & Reproducibility Impact

- Reduces memory-safety risk in privileged archive parsing (`tar`/`zstd`/metadata) compared to C/C++, provided `unsafe` is minimized/audited and `Cargo.lock` + `cargo vendor` supply chains are pinned identically to `sources.lock`.
- Explicitly documents the `stage0` Rust bootstrap binary as part of the M3 build-time trust anchor, preserving supply-chain transparency.

## References

- [The Rust Programming Language — Ownership](https://doc.rust-lang.org/book/ch04-01-what-is-ownership.html)
- [The rustc Book — Exploit Mitigations](https://doc.rust-lang.org/rustc/exploit-mitigations.html)
- [KDE Developer — Kirigami C++ Integration](https://develop.kde.org/docs/getting-started/kirigami/advanced-maincpp/)
- [Rust Compiler Development Guide — What Bootstrapping Does](https://rustc-dev-guide.rust-lang.org/building/bootstrapping/what-bootstrapping-does.html)
- [The Cargo Book — `cargo vendor`](https://doc.rust-lang.org/cargo/commands/cargo-vendor.html)
- [SQLite — Atomic Commit](https://www.sqlite.org/atomiccommit.html)

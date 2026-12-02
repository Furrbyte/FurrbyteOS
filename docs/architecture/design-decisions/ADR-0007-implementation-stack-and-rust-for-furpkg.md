# ADR-0007: Proposed Implementation Stack and Rust for `furpkg`

- **Status:** Proposed (to be finalized before Milestone M3)
- **Date:** 2026-12-02
- **Milestone:** M2 / M3 — Build Infrastructure & `furpkg`

---

## Context

Furrbyte Linux (`Furrbyte/FurrbyteOS`) has completed Milestone M1 (Bootstrap) using:
- `furrbyte_build` (`build/engine/furrbyte_build/`) implemented in pure Python 3.11+ standard library, and
- Bash build recipes (`bootstrap/recipes/`) executing GCC, Binutils, glibc, Linux, systemd, and GRUB upstream builds.

Earlier design specifications (`docs/packaging/*.md` and `README.md`) defined `.fur` Zstandard archives, Ed25519 signed repositories, `furpkg`, `libfur`, and `furrepo`, while leaving the implementation language open under Unresolved Question Q4 (`docs/architecture/unresolved-questions.md`).

This ADR records the proposed component technology stack prior to M2/M3 architecture finalization. **This document describes the proposed target stack only; `furpkg`, `libfur`, `furrepo`, the graphical manager, and the installer are not implemented yet.** Currently implemented code consists solely of the Python `furrbyte_build` orchestrator and shell bootstrap recipes.

---

## Proposed Decision

### 1. Target Component Stack

| Component | Proposed Stack | Responsibility | Current State |
| --- | --- | --- | --- |
| **`furpkg`** (package manager CLI) | **Rust** | Installation, removal, upgrades, dependency resolution, cryptographic & file verification | Planned (M3) |
| **`libfur`** (shared package library) | **Rust** | Single authoritative implementation of `.fur` format parsing, version comparison rules, and package operations | Planned (M3) |
| **`furrepo`** (repository tooling) | **Rust** (via `libfur`) | Generating and verifying Ed25519-signed repository metadata | Planned (M4) |
| **`furrbyte_build`** (build orchestrator) | **Python 3** (keep existing) | Driving builds, DAG ordering, build cache, manifests, and verification logs | Implemented (`M1`) |
| **Build recipes** | **Bash + declarative metadata** | Upstream configure/compile/install build instructions | Implemented (`M1` bootstrap) |
| **Graphical software manager** | **Qt 6 / QML / Kirigami** + thin C++ layer | Graphical UI displaying plans, progress, and results | Planned (M7+) |
| **Graphical installer** | **Qt 6 / QML** UI + system backend (**Rust candidate**) | User option selection and execution of a verified installation plan | Planned (M8) |
| **Welcome / Furrbyte settings** | **Qt 6 / QML / Kirigami** | First-run welcome screen, settings, and system status view | Planned (M7+) |
| **Installed package database** | **SQLite** *(proposed)* | Tracking installed packages, versions, file ownership, dependencies, and operation outcomes | Planned (M3) |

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

### 5. Rust Compiler Bootstrap & Supply-Chain Plan (M2 / M3)

Introducing Rust adds a dedicated compiler bootstrap requirement after M1:

- Standard `rustc` builds start from an existing prebuilt `stage0` compiler. Completely eliminating any prebuilt `stage0` seed binary is a separate, much harder problem and is **not** currently a Furrbyte project requirement.
- **Bootstrap workflow:**
  1. Complete and lock the M1 base LFS system (achieved in M1).
  2. Select and pin a compatible upstream Rust release version.
  3. Document provenance and perform fail-closed cryptographic verification of the `stage0` bootstrap compiler.
  4. Build the native target Furrbyte Rust toolchain from source using the pinned `stage0`.
  5. Compile `furpkg` / `libfur` / `furrepo` using Furrbyte's target Rust toolchain.
- Crate dependencies for `furpkg` must be pinned in `Cargo.lock` and archived/vendored via `cargo vendor` so builds run deterministically offline without unexpected network downloads.

### 6. Installed State Database (`SQLite`) & Filesystem Atomicity

- SQLite is proposed to store installed package state (installed packages, exact versions, per-file ownership, dependency graph, operation journal, and completion status).
- **Explicit limitation:** SQLite's atomic commit mechanism guarantees consistency of the **database file only** — it does **not** make replacement or removal of target filesystem files atomic.
- A dedicated filesystem transaction protocol (pre-flight staging, atomic swap/rename, sync points, and journal-driven crash recovery, integrated with M5/M8 Btrfs snapshot rollback where applicable) must coordinate filesystem mutations with SQLite transactions.

---

## Consequences

- Keeps M1/M2 build orchestration velocity intact in Python (`furrbyte_build`) with zero rewrite disruption.
- Establishes a clear roadmap prerequisite between M2 and M3: bootstrapping a verified `rustc`/`cargo` toolchain and `cargo vendor` workflow before implementing `libfur`, `furpkg`, and `furrepo`.
- Formal approval of this ADR (transitioning status from `Proposed` to `Accepted`) will resolve Unresolved Question Q4 before Milestone M3 starts.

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

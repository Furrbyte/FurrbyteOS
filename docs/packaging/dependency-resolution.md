# Dependency Resolution Specification

> [!NOTE]
> **Status:** Initial design specification for **Milestone M2/M3**. M1 currently uses an explicit static DAG (`build/manifests/m1-build-plan.toml` validated by `furrbyte_build.manifest`).

---

## 1. Two Resolution Domains

Furrbyte distinguishes between **build-time dependency ordering** (`furbuild`) and **runtime package installation solving** (`furpkg`):

1. **Build-Time DAG (`furbuild` / M1 `furrbyte_build`):**
   - Resolves `depends_on` edges between discrete build steps (separating multiple bootstrap passes such as `binutils-pass1`, `gcc-pass1`, `glibc-bootstrap`, `gcc-pass2`, and final `gcc`).
   - Enforces stage monotonicity and acyclicity via deterministic topological sort.
2. **Runtime SAT/Version-Constraint Solver (`furpkg` — M3):**
   - Resolves package installation, upgrades, removals, virtual `provides`, `conflicts`, and version ranges (`>=`, `<`, `=`) against the local installed database and verified `index.toml.zst`.

---

## 2. Deterministic Solver Invariants

1. **No Silent Cross-Channel Downgrades:** A solver must never downgrade a package or silently switch repositories/channels to satisfy a broken constraint without explicit user approval.
2. **Deterministic Tie-Breaking:** Given identical repository state and local DB, the solver must always produce the same ordered transaction plan.
3. **Explicit Breakage Reporting:** Unsatisfiable constraints or file conflicts must output exact dependency chains causing the failure rather than forcing partial installs.
4. **Build-Time vs. Runtime Separation:** Compilers, header packages, and build tools required only during `furbuild` do not become runtime dependencies of the resulting `.fur` package unless linked dynamically or explicitly declared.

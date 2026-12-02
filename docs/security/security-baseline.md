# Security Baseline Specification

> [!NOTE]
> **Status:** Design specification. Runtime OS security layers are **not implemented** in M1.0 (`furrbyte_build` currently enforces build-time host isolation and source verification only).

---

## Four-Layer Target Security Architecture (Milestone M5+)

| Layer | Planned Mechanisms | Target Milestone |
| --- | --- | --- |
| **1. Kernel** | KSPP-aligned kernel configuration (`CONFIG_SLAB_FREELIST_HARDENED`, `CONFIG_RANDOMIZE_BASE`, `CONFIG_MODULE_SIG`, lockdown baseline), restricted `sysctl` defaults (`kernel.kptr_restrict`, `kernel.dmesg_restrict`, `kernel.unprivileged_bpf_disabled`). | M5 |
| **2. System** | Single primary MAC mechanism (SELinux or AppArmor — see [Unresolved Question Q3](../architecture/unresolved-questions.md#q3-primary-mandatory-access-control-mac-mechanism)), `systemd` service hardening (`NoNewPrivileges`, `ProtectSystem=strict`, `PrivateTmp`, `ProtectHome`), default-deny host firewall. | M5 |
| **3. Application** | `seccomp-bpf` syscall filtering, Linux namespaces (`mount`, `net`, `pid`, `user`), isolated application profiles. | M5 / M6 |
| **4. Storage** | LUKS2 (`cryptsetup`) encryption with Argon2id KDF, separate boot/ESP handling, Btrfs snapshot integration, secure key management. | M5 / M8 |

## Cross-Cutting Baselines (M3–M5)

- **Software Supply Chain:** Signed repository metadata (Ed25519), SHA-256 file verification, anti-rollback protection, key separation (dev / test / production).
- **Least Privilege:** Non-root normal desktop sessions, explicit privilege elevation auditing, disabled unnecessary network listeners by default.

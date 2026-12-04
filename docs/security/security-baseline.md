# Security Baseline Specification

> [!NOTE]
> **Status:** The table describes the source baseline. Developer Beta 1 ships AppArmor, nftables, signed packages and LUKS2. Its published installer predates the Argon2id change. Existing volumes retain their original keyslot parameters.

---

## Four-Layer Target Security Architecture (Milestone M5+)

| Layer | Planned Mechanisms | Target Milestone |
| --- | --- | --- |
| **1. Kernel** | KSPP-aligned kernel configuration (`CONFIG_SLAB_FREELIST_HARDENED`, `CONFIG_RANDOMIZE_BASE`, `CONFIG_MODULE_SIG`, lockdown LSM available; enforcement depends on boot policy), restricted `sysctl` defaults (`kernel.kptr_restrict`, `kernel.dmesg_restrict`, `kernel.unprivileged_bpf_disabled`). | M5 |
| **2. System** | AppArmor, `systemd` service hardening (`NoNewPrivileges`, `ProtectSystem=strict`, `PrivateTmp`, `ProtectHome`), default-deny host firewall. | M5 |
| **3. Application** | `seccomp-bpf` syscall filtering, Linux namespaces (`mount`, `net`, `pid`, `user`), isolated application profiles. | M5 / M6 |
| **4. Storage** | LUKS2 (`cryptsetup`) encryption with Argon2id KDF, separate boot/ESP handling, Btrfs snapshot integration, secure key management. | M5 / M8 |

## Cross-Cutting Baselines (M3–M5)

- **Software Supply Chain:** Signed repository metadata (Ed25519), SHA-256 file verification, anti-rollback protection, key separation (dev / test / production).
- **Least Privilege:** Non-root normal desktop sessions, explicit privilege elevation auditing, disabled unnecessary network listeners by default.

# ADR-0010: AppArmor Mandatory Access Control, nftables Firewall, and M5 Security Core Baseline

- **Status:** Accepted (Milestone M5 — Developer Alpha Security Core)
- **Date:** 2026-12-02
- **Milestone:** M5 — Security Core

---

## Context

Unresolved Question Q3 (`docs/architecture/unresolved-questions.md`) left the choice of Mandatory Access Control (MAC) framework between AppArmor and SELinux open until Milestone M5. Furrbyte Linux builds every base package from upstream sources on an independent LFS 13.0-systemd base.

- **SELinux** requires filesystem-wide xattr labeling (`security.selinux`) across every package, installer, Live ISO overlay, and custom reference policy maintenance (~500+ policy modules).
- **AppArmor** operates path-based inside the Linux kernel (`CONFIG_SECURITY_APPARMOR=y`), integrates cleanly with ext4, Btrfs, OverlayFS, and SquashFS (crucial for M8/M9), requires zero filesystem relabeling, and allows targeted, auditable confinement profiles for specific binaries and services.

---

## Decision

1. **MAC Framework:** Adopt **AppArmor** (`CONFIG_SECURITY_APPARMOR=y`, `CONFIG_LSM="landlock,lockdown,yama,integrity,apparmor"`) together with Yama (`kernel.yama.ptrace_scope = 1`), Landlock, and seccomp-bpf.
2. **Kernel Hardening & Sysctl Baseline (`security/kernel-hardening/99-furrbyte-hardening.conf`):**
   - Enable KSPP kernel config options in `system/kernel/alpha-x86_64.config` (`HARDENED_USERCOPY`, `INIT_ON_ALLOC_DEFAULT_ON`, `STACKPROTECTOR_STRONG`, `STRICT_KERNEL_RWX`, `STRICT_MODULE_RWX`, `RANDOMIZE_BASE`, `DM_CRYPT`, `BTRFS_FS`).
   - Ship hardened sysctl defaults (`kptr_restrict=2`, `dmesg_restrict=1`, `yama.ptrace_scope=1`, `unprivileged_bpf_disabled=1`, `rp_filter=1`, `tcp_syncookies=1`, `protected_hardlinks=1`, `protected_symlinks=1`, `protected_fifos=2`, `protected_regular=2`).
3. **Host Firewall (`nftables`):** Default-deny inbound `inet furrbyte_filter` table allowing loopback, established/related traffic, and profile-controlled outbound rules (`Everyday`, `Privacy`, `Isolated` in M6).
4. **Systemd Service Hardening & Targeted AppArmor Confinement:**
   - Apply verified `systemd` drop-in sandboxing (`ProtectSystem=strict`, `ProtectHome=yes`, `NoNewPrivileges=yes`, `PrivateTmp=yes`, `CapabilityBoundingSet=...`) to Furrbyte services.
   - Ship and test targeted AppArmor profiles (enforced via `apparmor_parser` or kernel `/sys/kernel/security/apparmor`) demonstrating real enforcement: blocking disallowed file/network reads while keeping normal services and `furpkg` operations working.

---

## Honest Coverage Limits (Developer Alpha)

- Targeted AppArmor profiles confine explicitly named workloads; unconfined user applications are **not** globally MAC-isolated by installing AppArmor alone.
- UEFI Secure Boot key enrollment, TPM2 measured boot, and hardware-specific firmware mitigations remain **open / unverified** in Developer Alpha (QEMU OVMF testing uses standard unsigned UEFI boot).
- Full LUKS2 encrypted root unlock is prepared at the kernel/cryptsetup layer in M5 and completed end-to-end in M8 (installer + initramfs).

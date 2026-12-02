# Security Subsystem (`security/`)

**Target Milestone:** M5 — Security Core  
**Status:** Planned — Not implemented

## Responsibility

Runtime hardening and access control modules:
- `kernel-hardening/` — KSPP sysctl/kernel config profiles
- `access-control/` — Mandatory Access Control policy (SELinux or AppArmor, see Q3)
- `sandboxing/` — Seccomp and namespace application confinement
- `encryption/` — LUKS2 key management and encrypted root workflows
- `firewall/` — Default-deny host firewall rules
- `profiles/` — Security posture baseline profiles

> Note: M1.0 contains no runtime OS security controls; only build-time supply-chain/isolation checks exist in `build/engine/furrbyte_build/`.

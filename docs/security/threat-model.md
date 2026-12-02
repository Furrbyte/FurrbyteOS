# Security Threat Model — Furrbyte Linux

**Version:** 0.1  
**Active Scope (M1.0):** Build Pipeline & Supply-Chain Threat Model  
**Planned Scope (M3–M6):** Runtime OS, Package Ecosystem & OPSEC Threat Model *(not yet implemented)*

---

## 1. Honest Boundary Declaration

Furrbyte Linux in **M1** is a **minimal console bootstrap**, **not** an OPSEC workstation. Do not deploy M1 artifacts for sensitive workloads or adversarial environments. Active security controls in M1.0 are strictly limited to build-time supply-chain integrity and host workstation safety.

---

## 2. Active Threat Model: M1 Build & Supply Chain

### Protected Assets
1. **Developer / Build Host OS** (filesystems, boot sector, `/etc`, `/usr`, SSH/GPG keys, credentials).
2. **Git Repository Integrity** (`Furrbyte/FurrbyteOS` — free from unverified binaries, secret keys, or malicious build scripts).
3. **Target Rootfs & Boot Artifacts** (authenticity of compiled upstream sources).

### Threat Vectors & M1 Controls

| Threat | Mitigation Implemented in M1.0 | Remaining Gap / Planned Mitigation |
| --- | --- | --- |
| **Compromised mirror / MITM / tampered tarball** | HTTPS-only URLs enforced by `manifest.py`; fail-closed SHA-256 verification and isolated `GNUPGHOME` GPG signature validation (`gpg-detached`, `gpg-tar-sign`) in `verify.py`. MD5 rejected per ADR-0004. | Upstream public keys (`*.asc`) and SHA-256 pins not yet populated (`pending-pin`); GitHub tag/archive signature policy tracked in Q7. |
| **Path traversal / symlink escape in `sources_dir` or tarballs** | `safe_resolve_under()` resolves symlinks and blocks path escape (`PATH_ESCAPE`). | Safe archive extraction wrapper needed in M1.2 recipes (`tar --no-same-owner`, path validation). |
| **Host filesystem corruption / overwrite of `/boot` or `/usr`** | `validate_workspace()` blocks Git repo paths, host system roots, and `uid == 0`; rootless disk image assembly planned in M1.5. | Chroot/user-namespace recipe runner (`build/sandbox/`) not yet implemented (M1.2/M2). |
| **Host environment leakage (`LD_LIBRARY_PATH`, host libs)** | Sanitized `env -i` profile specified in `workspace-manifest.json` (`LC_ALL=POSIX`). | Post-build `readelf`/`ldd` binary audit tests planned in M1.2/M1.3. |
| **Secret / private key leakage into Git** | `.gitignore` blocks private key extensions (`*.key`, `*.pem`, `*.gpg`, etc.); `SECURITY.md` forbids key commits. | Automated secret-scanning hook/CI check planned in M2/M4. |
| **Line-ending corruption (`CRLF` in shell scripts)** | `.gitattributes` enforces `eol=lf`; CI checks zero `\r` in `.sh` files. | — |

---

## 3. Planned Threat Model: Runtime & Package Ecosystem (M3–M6 — Not Implemented)

Once M3–M6 are implemented, Furrbyte targets protection against:
- **Repository tampering & rollback attacks:** Ed25519 signed `.fur` repository metadata with monotonic timestamp/epoch rollback checks (`furverify`).
- **Privilege escalation & lateral movement between apps:** Kernel hardening (KSPP), single MAC framework (SELinux or AppArmor), seccomp filters, namespaces, minimal `systemd` sandboxing.
- **Physical disk theft / cold-storage exposure:** LUKS2 encrypted root + swap policy, safe key lifecycle management.
- **Network / DNS metadata leakage (Privacy & Isolated profiles):** Explicit threat boundaries documented per profile without claiming absolute anonymity.

# Security Policy — Furrbyte Linux

## Scope & Honest Security Posture

Furrbyte Linux is currently in **Milestone M1.0 (Engineering Foundation)**.
- **Implemented security controls** today are restricted to build-time supply-chain and host-safety checks (`furrbyte_build`: workspace isolation validation, non-root guardrails, HTTPS manifest enforcement, fail-closed SHA-256 verification, and isolated `GNUPGHOME` GPG signature verification).
- **Runtime security controls** (kernel hardening, MAC via SELinux/AppArmor, seccomp/namespaces sandboxing, LUKS2 storage encryption, signed `.fur` repositories, and OPSEC privacy profiles) are **planned for Milestones M3–M6** and are **not implemented**.

## Mandatory Repository & Build Security Rules

1. **No private keys or credentials in Git.** Never commit signing keys (`.key`, `.pem`, `.sec`, `.priv`, private `.gpg` keyrings), tokens, or passwords. Only audited **public** verification keys (`*.asc`) may be stored in `bootstrap/manifests/keyrings/`.
2. **Never execute package recipes as host `root`.** Host validation and workspace initialization refuse `uid == 0` on POSIX systems by default.
3. **Never bypass verification.** Do not execute downloaded scripts directly (`curl | sh`), do not downgrade `https://` source URLs to `http://`, and do not bypass SHA-256 or GPG signature checks. MD5 digests are rejected as a security primitive (see [ADR-0004](docs/architecture/design-decisions/ADR-0004-source-supply-chain-verification.md)).
4. **Strict host isolation.** Never target host system directories (`/`, `/usr`, `/etc`, `/boot`, `C:\Windows`, etc.) or inside the Git checkout as build workspaces.

## Reporting Vulnerabilities

If you discover a security vulnerability in Furrbyte tooling, build isolation, manifests, or future OS components:

1. **Do not** disclose exploitable details or leaked credentials in public issues or pull requests.
2. Report privately to the Furrbyte maintainers via GitHub Private Vulnerability Reporting (Security Advisories) on `Furrbyte/FurrbyteOS`.
3. Include affected files/components, reproduction steps, security impact, and any suggested remediation.

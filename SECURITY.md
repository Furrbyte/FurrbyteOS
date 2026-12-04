# Security Policy — Furrbyte Linux

## Scope & Honest Security Posture

Developer Beta 1 ships a signed native package repository, AppArmor profiles, a host firewall and LUKS2 installation. The published Beta 1 images predate the current installer and package-manager fixes. Use disposable virtual disks when testing those images. See the [security baseline](docs/security/security-baseline.md) for the controls and their limits.

If you installed Beta 1 with the command-line installer and accepted its default credentials, change the installed user password with `passwd` and the root password with `sudo passwd root`. Updating the installer affects future installations. Existing encrypted disks keep their original LUKS2 keyslot parameters.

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

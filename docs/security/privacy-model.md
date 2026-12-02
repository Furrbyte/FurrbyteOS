# Privacy Model Specification

> [!NOTE]
> **Status:** Design specification for **Milestone M6 — Networking & Privacy Profiles**. None of these profiles are implemented in M1.0.

---

## Design Principle: Explicit Boundaries, No False Anonymity Claims

Privacy profiles constrain identifiable system behavior, network exposure, and cross-application access. **None of the profiles claim absolute anonymity** against global passive adversaries or compromised applications; every profile must document its exact protections and residual risks.

---

## Planned Profiles

### 1. `Everyday` (Default Desktop & Development)
- **Intended Use:** General workstation tasks, software development, media, standard web browsing.
- **Controls:** Baseline host firewall (inbound deny), MAC enforcement, minimal default telemetry (zero distro telemetry), encrypted storage (if configured at install).
- **Boundaries:** Direct LAN/WAN routing; standard DNS resolver configuration unless changed by user.

### 2. `Privacy` (Minimized Metadata & Network Control)
- **Intended Use:** Reduced network/fingerprint exposure during regular connectivity.
- **Controls:** Enforced encrypted/authenticated DNS (DoT/DoH/local validating resolver, no plaintext DNS leaks via firewall rules), MAC-address randomization per network/session, strict egress/application firewall rules, disabled unnecessary background discovery/mDNS/telemetry daemons.
- **Boundaries:** Protects local link metadata and DNS confidentiality; does not mask destination IP addresses from ISP/upstream routers without external routing (VPN/Tor).

### 3. `Isolated` (Compartmentalized Workloads)
- **Intended Use:** High-risk document inspection, untrusted software execution, compartmentalized identities.
- **Controls:** Dedicated ephemeral or isolated user/container/VM compartments, strict filesystem/device/clipboard/camera/microphone denial by default, restricted or null network namespaces per compartment.
- **Boundaries:** Constrained by host kernel isolation boundaries and hardware side-channel limits.

# Privacy Model Specification

> [!NOTE]
> **Status:** The three profiles ship as nftables rulesets. Resolver integration below applies to the updated profile manager.

---

## Design Principle: Explicit Boundaries, No False Anonymity Claims

Privacy profiles constrain identifiable system behavior, network exposure, and cross-application access. **None of the profiles claim absolute anonymity** against global passive adversaries or compromised applications; every profile must document its exact protections and residual risks.

---

## Firewall profiles

### 1. `Everyday` (Default Desktop & Development)
- **Intended Use:** General workstation tasks, software development, media, standard web browsing.
- **Controls:** Baseline host firewall (inbound deny), MAC enforcement, minimal default telemetry (zero distro telemetry), encrypted storage (if configured at install).
- **Boundaries:** Direct LAN/WAN routing; standard DNS resolver configuration unless changed by user.

### 2. `Privacy` (Minimized Metadata & Network Control)
- **Intended Use:** Reduced network/fingerprint exposure during regular connectivity.
- **Controls:** The system resolver uses authenticated DNS-over-TLS to Quad9. The firewall blocks off-host DNS on port 53 and selected local discovery ports. Switching back restores the previous resolver configuration. Hardware-address settings are controlled by NetworkManager.
- **Boundaries:** Protects local link metadata and DNS confidentiality; does not mask destination IP addresses from ISP/upstream routers without external routing (VPN/Tor).

### 3. `Isolated` (Compartmentalized Workloads)
- **Intended Use:** High-risk document inspection, untrusted software execution, compartmentalized identities.
- **Controls:** The host firewall permits only loopback traffic. Application, device and filesystem isolation require separate sandbox configuration.
- **Boundaries:** Constrained by host kernel isolation boundaries and hardware side-channel limits.

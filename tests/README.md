# Test Suites (`tests/`)

**Target Milestones:** M1.0+  
**Status:** Partially implemented

## Layout

- `unit/` — Unit tests for `furrbyte_build` (`host_check`, `workspace`, `manifest`, `verify`) — **Implemented & Tested (M1.0)**.
- `integration/` — End-to-end CLI tests for `python -m furrbyte_build` — **Implemented & Tested (M1.0)**.
- `boot/` — Automated QEMU UEFI boot & login verification — **Planned (M1.6)**.
- `security/` — Host-isolation, MAC, sandboxing, and signature-enforcement security tests — **Planned (M1.5–M5)**.
- `reproducibility/` — Deterministic rebuild & bit-for-bit verification tests — **Planned (M2+)**.

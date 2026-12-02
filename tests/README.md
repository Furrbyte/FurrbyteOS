# Test Suites (`tests/`)

**Target Milestones:** M1.0+  
**Status:** Implemented & Tested (`unit/`, `integration/`, `boot/`); `security/` & `reproducibility/` planned

## Layout

- `unit/` — Unit tests for `furrbyte_build` and Stage 4/M1.6 tooling (`test_host_check.py`, `test_workspace.py`, `test_manifest.py`, `test_verify.py`, `test_toolchain.py`, `test_temp_tools.py`, `test_system_builder.py`, `test_boot_verify.py`) — **Implemented & Tested (`M1`)**.
- `integration/` — End-to-end CLI tests for `python -m furrbyte_build` — **Implemented & Tested (`M1`)**.
- `boot/` — Automated QEMU/OVMF+KVM UEFI boot, unprivileged `furuser` login, `systemd` PID 1, `reboot`, and `poweroff` verification (`verify_qemu_boot.py`) — **Implemented & Tested (`M1.6`, `10/10 PASS`)**.
- `security/` — MAC, sandboxing, and signature-enforcement security tests — **Planned (`M4–M5`)**.
- `reproducibility/` — Deterministic rebuild & bit-for-bit verification tests — **Planned (`M2+`)**.

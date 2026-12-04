"""Unit tests for Wave 2 audit hardening (Issues #12, #13, #15, #18, #19 & GHSA-p39r-xc96-p6j4)."""

from __future__ import annotations

import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

REAL_REPO = Path(__file__).resolve().parents[2]
BUILD_SCRIPTS = REAL_REPO / "build" / "scripts"
RECIPES_ROOT = REAL_REPO / "bootstrap" / "recipes"


def _load_script_module(module_name: str, script_path: Path):
    if str(BUILD_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(BUILD_SCRIPTS))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_assembler_rejects_forbidden_etc_mutable_and_account_payloads(tmp_path: Path) -> None:
    mod = _load_script_module("assemble_packaged_rootfs", BUILD_SCRIPTS / "assemble-packaged-rootfs.py")

    for forbidden in (
        "etc/machine-id",
        "etc/shadow",
        "etc/shadow-",
        "etc/gshadow",
        "etc/gshadow-",
        "etc/passwd",
        "etc/passwd-",
        "etc/group",
        "etc/group-",
    ):
        assert mod.is_forbidden_payload_path(forbidden) is True
        assert mod.is_excluded(forbidden) is True

        stg = tmp_path / f"stg-{forbidden.replace('/', '_')}"
        target = stg / forbidden
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("sensitive", encoding="utf-8")
        with pytest.raises(RuntimeError, match="forbidden mutable/account state"):
            mod.assert_no_forbidden_payload_paths(stg, "test-pkg")

    # .wants symlinks and M1 grub.cfg are also excluded from payloads
    assert mod.is_excluded("etc/systemd/system/getty.target.wants/serial-getty@ttyS0.service") is True
    assert mod.is_excluded("etc/systemd/system/multi-user.target.wants/systemd-networkd.service") is True
    assert mod.is_excluded("boot/grub/grub.cfg") is True

    # Normal /etc config files are NOT forbidden and pass assertion
    clean_stg = tmp_path / "stg-clean"
    (clean_stg / "etc" / "pam.d").mkdir(parents=True)
    (clean_stg / "etc" / "login.defs").write_text("HOME_MODE 0700\n", encoding="utf-8")
    (clean_stg / "etc" / "pam.d" / "passwd").write_text("auth required pam_unix.so\n", encoding="utf-8")
    mod.assert_no_forbidden_payload_paths(clean_stg, "shadow")


def test_assembler_automatically_marks_all_etc_non_dirs_as_config_files(tmp_path: Path) -> None:
    mod = _load_script_module("assemble_packaged_rootfs", BUILD_SCRIPTS / "assemble-packaged-rootfs.py")

    stg = tmp_path / "stg"
    (stg / "etc" / "default").mkdir(parents=True)
    (stg / "usr" / "bin").mkdir(parents=True)
    (stg / "etc" / "login.defs").write_text("HOME_MODE 0700\n", encoding="utf-8")
    (stg / "etc" / "default" / "useradd").write_text("SHELL=/bin/bash\n", encoding="utf-8")
    (stg / "usr" / "bin" / "passwd").write_bytes(b"bin")

    cfgs = mod.collect_etc_config_files(stg)
    assert cfgs == ["etc/default/useradd", "etc/login.defs"]

    # Explicit exemption works when requested
    cfgs_exempt = mod.collect_etc_config_files(stg, exempt_config_files={"etc/default/useradd"})
    assert cfgs_exempt == ["etc/login.defs"]


def test_assembler_spdx_license_accuracy_and_preservation() -> None:
    mod = _load_script_module("assemble_packaged_rootfs", BUILD_SCRIPTS / "assemble-packaged-rootfs.py")

    expected = {
        "glibc": "LGPL-2.1-or-later",
        "systemd": "LGPL-2.1-or-later",
        "shadow": "BSD-3-Clause",
        "python": "PSF-2.0",
        "openssl": "Apache-2.0",
        "zlib": "Zlib",
        "bzip2": "bzip2-1.0.6",
        "xz": "0BSD",
        "zstd": "BSD-3-Clause",
        "curl": "curl",
        "expat": "MIT",
        "libffi": "MIT",
        "ncurses": "MIT",
    }
    for pkg, lic in expected.items():
        assert mod.resolve_package_license(pkg) == lic, f"Wrong SPDX license for {pkg}"

    # Non-hardcoded packages preserve their existing metadata license instead of defaulting to GPL-3.0-or-later
    assert mod.resolve_package_license("custom-app", existing_license="MPL-2.0") == "MPL-2.0"
    assert mod.resolve_package_license("unknown-pkg") == "NOASSERTION"

    # Verify every Stage 3 step in m1-build-plan.toml resolves to a non-empty SPDX license
    sources_raw = tomllib.loads((REAL_REPO / "bootstrap/manifests/sources.lock").read_text(encoding="utf-8"))
    lic_by_src = {s["id"]: str(s.get("license", "")).strip() for s in sources_raw.get("sources", [])}
    plan_raw = tomllib.loads((REAL_REPO / "build/manifests/m1-build-plan.toml").read_text(encoding="utf-8"))
    for step in plan_raw.get("steps", []):
        if step.get("stage") == "base-system":
            resolved = mod.resolve_package_license(
                step["id"], source_licenses=lic_by_src, source_ids=step.get("sources", [])
            )
            assert resolved and resolved != "NOASSERTION", f"Unmapped license for Stage 3 step {step['id']}"


def test_no_native_cpu_flags_in_bootstrap_recipes() -> None:
    forbidden = ("-march=native", "--with-gcc-arch=native")
    recipes = sorted(RECIPES_ROOT.rglob("*.sh"))
    assert recipes, "No bootstrap recipes found"
    violations: list[str] = []
    for path in recipes:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for token in forbidden:
                if token in line:
                    violations.append(f"{path.relative_to(REAL_REPO)}:{lineno}: {token}")
    assert violations == [], f"Host-native CPU flags found in recipes: {violations}"

    # Verify GMP portable build flags and libffi x86-64 baseline
    gmp_text = (RECIPES_ROOT / "stage3" / "16-gmp.sh").read_text(encoding="utf-8")
    assert "configfsf.guess" in gmp_text and "configfsf.sub" in gmp_text and "--enable-fat" in gmp_text
    libffi_text = (RECIPES_ROOT / "stage3" / "41-libffi.sh").read_text(encoding="utf-8")
    assert "--with-gcc-arch=x86-64" in libffi_text


def test_audit_chroot_defaults_to_offline_network() -> None:
    script = (REAL_REPO / "bootstrap" / "scripts" / "run-in-audit-chroot.sh").read_text(encoding="utf-8")
    assert 'OFFLINE_NET="${AUDIT_OFFLINE_NET:-1}"' in script


def test_live_iso_broadened_private_key_scan_and_machine_id_check(tmp_path: Path) -> None:
    mod = _load_script_module("build_live_iso", BUILD_SCRIPTS / "build-live-iso.py")

    root = tmp_path / "live-root"
    # Public cert stores should be ignored
    (root / "etc" / "ssl" / "certs").mkdir(parents=True)
    (root / "etc" / "ssl" / "certs" / "ca.pem").write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
    (root / "usr" / "share" / "ca-certificates").mkdir(parents=True)
    (root / "usr" / "share" / "ca-certificates" / "root.pem").write_text("cert", encoding="utf-8")
    (root / "usr" / "lib" / "ssl").mkdir(parents=True)
    (root / "usr" / "lib" / "ssl" / "public.key").write_text("ignored-store", encoding="utf-8")
    # Public-only CA bundle outside cert stores (e.g. Python certifi) is allowed
    (root / "usr" / "lib" / "python").mkdir(parents=True)
    (root / "usr" / "lib" / "python" / "cacert.pem").write_text(
        "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8"
    )
    assert mod.scan_live_rootfs_private_keys(root) == []

    # Private keys anywhere else (including /var and /usr) MUST be caught
    (root / "var" / "lib" / "app").mkdir(parents=True)
    (root / "var" / "lib" / "app" / "tls.key").write_text("secret", encoding="utf-8")
    (root / "usr" / "local" / "etc").mkdir(parents=True)
    (root / "usr" / "local" / "etc" / "priv.pem").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
    (root / "etc" / "ssh").mkdir(parents=True)
    (root / "etc" / "ssh" / "ssh_host_ed25519_key").write_text("sshkey", encoding="utf-8")
    (root / "home" / "u" / ".ssh").mkdir(parents=True)
    (root / "home" / "u" / ".ssh" / "id_ecdsa").write_text("ecdsa", encoding="utf-8")

    found = sorted(mod.scan_live_rootfs_private_keys(root))
    assert found == [
        "etc/ssh/ssh_host_ed25519_key",
        "home/u/.ssh/id_ecdsa",
        "usr/local/etc/priv.pem",
        "var/lib/app/tls.key",
    ]

    # Machine-id check
    assert mod.is_machine_id_sanitized(root) is True
    (root / "etc" / "machine-id").write_text("", encoding="utf-8")
    assert mod.is_machine_id_sanitized(root) is True
    (root / "etc" / "machine-id").write_text("0123456789abcdef0123456789abcdef\n", encoding="utf-8")
    assert mod.is_machine_id_sanitized(root) is False

    # Build ID determinism
    bid1 = mod.compute_live_build_id(1700000000, "6.18.66-furrbyte-alpha", "a" * 64, ["b.fur", "a.fur"])
    bid2 = mod.compute_live_build_id(1700000000, "6.18.66-furrbyte-alpha", "a" * 64, ["a.fur", "b.fur"])
    assert bid1 == bid2 and len(bid1) == 32


def test_live_sbom_includes_boot_artifacts_and_installer(tmp_path: Path) -> None:
    mod = _load_script_module("generate_live_sbom", BUILD_SCRIPTS / "generate-live-sbom.py")

    iso_root = tmp_path / "iso"
    (iso_root / "live").mkdir(parents=True)
    (iso_root / "EFI" / "BOOT").mkdir(parents=True)
    (iso_root / "live" / "filesystem.squashfs").write_bytes(b"sqfs-bytes")
    (iso_root / "live" / "vmlinuz").write_bytes(b"kernel-bytes")
    (iso_root / "live" / "initramfs.img").write_bytes(b"initramfs-bytes")
    (iso_root / "EFI" / "BOOT" / "BOOTX64.EFI").write_bytes(b"grub-efi-bytes")
    inst_bin = tmp_path / "furrbyte-installer"
    inst_bin.write_bytes(b"installer-bin-bytes")

    report = {"kernel_release": "6.18.66-furrbyte-alpha", "build_id": "deadbeef" * 4}
    artifacts = mod.collect_iso_artifact_packages(
        iso_extract_root=iso_root,
        build_report=report,
        installer_bin=inst_bin,
    )
    names = {a["name"] for a in artifacts}
    assert names == {
        "furrbyte-live-squashfs",
        "furrbyte-live-kernel",
        "furrbyte-live-initramfs",
        "furrbyte-live-grub-efi",
        "furrbyte-installer",
    }
    doc = mod.build_spdx_document(iso_name="furrbyte-live", iso_sha256="b" * 64, packages=artifacts)
    assert doc["spdxVersion"] == "SPDX-2.3"
    assert len(doc["packages"]) == 5
    assert len(doc["relationships"]) == 5


def test_ventoy_exfat_partition_image_builder(tmp_path: Path) -> None:
    mod = _load_script_module("verify_ventoy_iso_boot", REAL_REPO / "tests" / "boot" / "verify_ventoy_iso_boot.py")

    iso = tmp_path / "furrbyte-test.iso"
    iso.write_bytes(b"ISO9660_PAYLOAD" * 4096)
    part = tmp_path / "ventoy.exfat"
    size = mod.build_exfat_partition_image(iso, part, label="VENTOY_SIM")
    assert size == part.stat().st_size
    data = part.read_bytes()
    assert data[3:11] == b"EXFAT   "
    assert data[510:512] == b"\x55\xaa"
    # Backup boot region at sector 12 matches Main boot region at sector 0
    assert data[0 : 12 * 512] == data[12 * 512 : 24 * 512]

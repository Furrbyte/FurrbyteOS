"""Unit tests for furrbyte_build.manifest parsing and DAG validation."""

from __future__ import annotations

from pathlib import Path

from furrbyte_build.manifest import validate_manifests

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_SOURCES = REPO_ROOT / "bootstrap" / "manifests" / "sources.lock"
REAL_PLAN = REPO_ROOT / "build" / "manifests" / "m1-build-plan.toml"


def test_real_m1_manifests_are_valid_and_acyclic() -> None:
    report = validate_manifests(REAL_SOURCES, REAL_PLAN)

    assert report.valid is True
    assert report.errors == []
    assert report.total_sources == 70
    assert report.pinned_sources == 70
    assert report.pending_pin_sources == 0
    assert report.total_steps > 80
    assert len(report.build_order) == report.total_steps

    order = {step_id: idx for idx, step_id in enumerate(report.build_order)}
    assert order["binutils-pass1"] < order["gcc-pass1"]
    assert order["gcc-pass1"] < order["glibc-bootstrap"]
    assert order["linux-api-headers"] < order["glibc-bootstrap"]
    assert order["glibc-bootstrap"] < order["libstdc++-pass1"]
    assert order["systemd"] < order["rootfs-config"] < order["uefi-disk-image"]
    assert order["linux-kernel"] < order["uefi-disk-image"]
    assert order["grub-efi"] < order["uefi-disk-image"]


def _write_pair(tmp_path: Path, sources_toml: str, plan_toml: str) -> tuple[Path, Path]:
    src = tmp_path / "sources.lock"
    pln = tmp_path / "plan.toml"
    src.write_text(sources_toml, encoding="utf-8", newline="\n")
    pln.write_text(plan_toml, encoding="utf-8", newline="\n")
    return src, pln


def test_rejects_http_urls_bad_sha256_and_path_filename(tmp_path: Path) -> None:
    sources_toml = """
schema_version = 1

[[sources]]
id = "pkg-a"
name = "pkg-a"
version = "1.0"
filename = "../pkg-a-1.0.tar.xz"
urls = ["http://insecure.example.org/pkg-a-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "not-a-valid-sha256"
signature_type = "none"
signature_url = ""
"""
    plan_toml = """
schema_version = 1
stages = ["bootstrap-toolchain"]

[[steps]]
id = "step-a"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["pkg-a"]
depends_on = []
target = "cross-tools"
recipe_status = "planned"
description = "Test step"
"""
    src, pln = _write_pair(tmp_path, sources_toml, plan_toml)
    report = validate_manifests(src, pln)

    assert report.valid is False
    joined = "\n".join(report.errors)
    assert "insecure or invalid URL" in joined
    assert "basename" in joined
    assert "64 lowercase hex" in joined


def test_rejects_circular_dependencies(tmp_path: Path) -> None:
    sources_toml = """
schema_version = 1

[[sources]]
id = "pkg-a"
name = "pkg-a"
version = "1.0"
filename = "pkg-a-1.0.tar.xz"
urls = ["https://example.org/pkg-a-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
"""
    plan_toml = """
schema_version = 1
stages = ["bootstrap-toolchain"]

[[steps]]
id = "step-a"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["pkg-a"]
depends_on = ["step-b"]
target = "cross-tools"
recipe_status = "planned"
description = "A"

[[steps]]
id = "step-b"
stage = "bootstrap-toolchain"
order_hint = 20
sources = []
depends_on = ["step-a"]
target = "cross-tools"
recipe_status = "planned"
description = "B"
"""
    src, pln = _write_pair(tmp_path, sources_toml, plan_toml)
    report = validate_manifests(src, pln)

    assert report.valid is False
    assert any("cycle" in err.lower() for err in report.errors)


def test_rejects_stage_order_violation_and_orphan_source(tmp_path: Path) -> None:
    sources_toml = """
schema_version = 1

[[sources]]
id = "pkg-a"
name = "pkg-a"
version = "1.0"
filename = "pkg-a-1.0.tar.xz"
urls = ["https://example.org/pkg-a-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""

[[sources]]
id = "orphan"
name = "orphan"
version = "1.0"
filename = "orphan-1.0.tar.xz"
urls = ["https://example.org/orphan-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
"""
    plan_toml = """
schema_version = 1
stages = ["bootstrap-toolchain", "base-system"]

[[steps]]
id = "early"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["pkg-a"]
depends_on = ["late"]
target = "cross-tools"
recipe_status = "planned"
description = "Early depending on late"

[[steps]]
id = "late"
stage = "base-system"
order_hint = 10
sources = []
depends_on = []
target = "final-rootfs"
recipe_status = "planned"
description = "Late step"
"""
    src, pln = _write_pair(tmp_path, sources_toml, plan_toml)
    report = validate_manifests(src, pln)

    assert report.valid is False
    joined = "\n".join(report.errors)
    assert "Stage ordering violation" in joined
    assert "Orphan source" in joined


def test_rejects_missing_provenance_and_bad_fingerprint_on_pinned(tmp_path: Path) -> None:
    sources_toml = """
schema_version = 1

[[sources]]
id = "pkg-signed"
name = "pkg-signed"
version = "1.0"
filename = "pkg-signed-1.0.tar.xz"
urls = ["https://example.org/pkg-signed-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
signature_type = "gpg-detached"
signature_url = "https://example.org/pkg-signed-1.0.tar.xz.sig"
provenance_method = ""
provenance_reference = ""
gpg_fingerprint = "bad-fp"
provenance_verified_at = "2026/12/02"

[[sources]]
id = "pkg-unsigned"
name = "pkg-unsigned"
version = "1.0"
filename = "pkg-unsigned-1.0.tar.xz"
urls = ["https://example.org/pkg-unsigned-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/pkg-unsigned-1.0.tar.xz"
provenance_verified_at = "2026-12-02"
allow_expired_key = true
"""
    plan_toml = """
schema_version = 1
stages = ["bootstrap-toolchain"]

[[steps]]
id = "step-a"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["pkg-signed", "pkg-unsigned"]
depends_on = []
target = "cross-tools"
recipe_status = "planned"
description = "Test"
"""
    src, pln = _write_pair(tmp_path, sources_toml, plan_toml)
    report = validate_manifests(src, pln)

    assert report.valid is False
    joined = "\n".join(report.errors)
    assert "provenance_method" in joined
    assert "provenance_reference" in joined
    assert "provenance_verified_at" in joined
    assert "gpg_fingerprint" in joined
    assert "allow_expired_key=true" in joined

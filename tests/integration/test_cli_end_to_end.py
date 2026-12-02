"""End-to-end CLI integration tests for `python -m furrbyte_build`."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "build" / "engine"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ENGINE_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(ENGINE_DIR)
    return subprocess.run(
        [sys.executable, "-m", "furrbyte_build", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_manifest_check_real_manifests() -> None:
    proc = _run_cli("manifest-check", "--print-order", "--json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["valid"] is True
    assert payload["total_sources"] == 70
    assert payload["pinned_sources"] == 70
    assert payload["pending_pin_sources"] == 0
    assert len(payload["build_order"]) == payload["total_steps"]


def test_cli_manifest_check_require_all_pinned_passes_real_and_fails_unpinned(tmp_path: Path) -> None:
    proc_real = _run_cli("manifest-check", "--require-all-pinned", "--json")
    assert proc_real.returncode == 0
    payload_real = json.loads(proc_real.stdout)
    assert payload_real["require_all_pinned_satisfied"] is True

    unpinned_lock = tmp_path / "sources.lock"
    unpinned_lock.write_text(
        """schema_version = 1

[[sources]]
id = "demo"
name = "demo"
version = "1.0"
filename = "demo-1.0.tar.xz"
urls = ["https://example.org/demo-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
""",
        encoding="utf-8",
        newline="\n",
    )
    plan = tmp_path / "plan.toml"
    plan.write_text(
        """schema_version = 1
stages = ["bootstrap-toolchain"]

[[steps]]
id = "s1"
stage = "bootstrap-toolchain"
order_hint = 10
sources = ["demo"]
depends_on = []
target = "cross-tools"
recipe_status = "planned"
description = "Demo"
""",
        encoding="utf-8",
        newline="\n",
    )
    proc_unpinned = _run_cli(
        "manifest-check",
        "--sources",
        str(unpinned_lock),
        "--plan",
        str(plan),
        "--require-all-pinned",
        "--json",
    )
    assert proc_unpinned.returncode == 2
    assert json.loads(proc_unpinned.stdout)["require_all_pinned_satisfied"] is False


def test_cli_verify_sources_fails_closed_missing_and_unpinned(tmp_path: Path) -> None:
    empty_sources = tmp_path / "sources"
    empty_sources.mkdir()
    proc = _run_cli("verify-sources", "--sources-dir", str(empty_sources), "--json")
    assert proc.returncode == 2
    payload = json.loads(proc.stdout)
    assert payload["passed"] is False
    assert payload["failed_count"] == 70
    assert all(item["reason"].startswith("MISSING_FILE") for item in payload["results"])

    unpinned_lock = tmp_path / "unpinned.lock"
    unpinned_lock.write_text(
        """schema_version = 1

[[sources]]
id = "demo"
name = "demo"
version = "1.0"
filename = "demo-1.0.tar.xz"
urls = ["https://example.org/demo-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
""",
        encoding="utf-8",
        newline="\n",
    )
    proc_unpinned = _run_cli(
        "verify-sources", "--sources", str(unpinned_lock), "--sources-dir", str(empty_sources), "--json"
    )
    assert proc_unpinned.returncode == 2
    assert json.loads(proc_unpinned.stdout)["results"][0]["reason"].startswith("UNPINNED_SHA256")


def test_cli_verify_sources_pinned_fixture_writes_report(tmp_path: Path) -> None:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    artifact = sources_dir / "fixture-1.0.tar.xz"
    content = b"verified fixture archive"
    artifact.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()

    sources_lock = tmp_path / "sources.lock"
    sources_lock.write_text(
        f"""schema_version = 1

[[sources]]
id = "fixture"
name = "fixture"
version = "1.0"
filename = "fixture-1.0.tar.xz"
urls = ["https://example.org/fixture-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "{digest}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/fixture-1.0.tar.xz"
provenance_verified_at = "2026-12-02"
""",
        encoding="utf-8",
        newline="\n",
    )
    report_path = tmp_path / "reports" / "verify-report.json"

    proc = _run_cli(
        "verify-sources",
        "--sources",
        str(sources_lock),
        "--sources-dir",
        str(sources_dir),
        "--json",
        "--report",
        str(report_path),
    )
    assert proc.returncode == 0
    assert report_path.is_file()
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["passed"] is True
    assert saved["passed_count"] == 1


def test_cli_workspace_check_rejects_repo_and_initializes_outside(tmp_path: Path) -> None:
    proc_bad = _run_cli("workspace-check", "--workspace", str(REPO_ROOT), "--json")
    assert proc_bad.returncode == 2
    bad_payload = json.loads(proc_bad.stdout)
    assert bad_payload["valid"] is False

    ws_dir = tmp_path / "outside-ws"
    proc_good = _run_cli(
        "workspace-check",
        "--workspace",
        str(ws_dir),
        "--init",
        "--min-free-gib",
        "1.0",
        "--json",
    )
    assert proc_good.returncode == 0
    good_payload = json.loads(proc_good.stdout)
    assert good_payload["valid"] is True
    assert good_payload["initialized"] is True
    assert (ws_dir / "sources").is_dir()
    assert (ws_dir / "manifests" / "workspace-manifest.json").is_file()


def test_cli_host_check_json_matches_actual_os() -> None:
    proc = _run_cli("host-check", "--json")
    payload = json.loads(proc.stdout)
    assert payload["host_os"] == platform.system()
    assert isinstance(payload["checks"], list) and len(payload["checks"]) > 0

    if platform.system() != "Linux":
        assert proc.returncode == 2
        assert payload["passed"] is False
    else:
        assert proc.returncode in (0, 2)

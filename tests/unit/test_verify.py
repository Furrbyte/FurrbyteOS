"""Unit tests for furrbyte_build.verify fail-closed verification."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from furrbyte_build.models import CheckStatus
from furrbyte_build.verify import fetch_sources, parse_gpg_status, verify_gpg_signature, verify_sources


def _write_sources_lock(path: Path, entries_toml: str) -> Path:
    path.write_text("schema_version = 1\n" + entries_toml, encoding="utf-8", newline="\n")
    return path


def test_pinned_sources_verify_successfully(tmp_path: Path) -> None:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    tarball = sources_dir / "demo-1.0.tar.xz"
    payload = b"furrbyte reproducible payload"
    tarball.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    manifest = _write_sources_lock(
        tmp_path / "sources.lock",
        f"""
[[sources]]
id = "demo"
name = "demo"
version = "1.0"
filename = "demo-1.0.tar.xz"
urls = ["https://example.org/demo-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "{digest}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/demo-1.0.tar.xz"
provenance_verified_at = "2026-12-02"
""",
    )

    report = verify_sources(manifest, sources_dir)
    assert report.passed is True
    assert report.passed_count == 1
    assert report.failed_count == 0
    assert report.results[0].actual_sha256 == digest


def test_corrupted_file_fails_with_sha256_mismatch(tmp_path: Path) -> None:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    tarball = sources_dir / "demo-1.0.tar.xz"
    tarball.write_bytes(b"tampered bytes")

    manifest = _write_sources_lock(
        tmp_path / "sources.lock",
        """
[[sources]]
id = "demo"
name = "demo"
version = "1.0"
filename = "demo-1.0.tar.xz"
urls = ["https://example.org/demo-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "0000000000000000000000000000000000000000000000000000000000000000"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/demo-1.0.tar.xz"
provenance_verified_at = "2026-12-02"
""",
    )

    report = verify_sources(manifest, sources_dir)
    assert report.passed is False
    assert report.results[0].status == CheckStatus.FAIL
    assert report.results[0].reason.startswith("SHA256_MISMATCH")


def test_missing_file_and_unpinned_source_fail_closed(tmp_path: Path) -> None:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()

    manifest = _write_sources_lock(
        tmp_path / "sources.lock",
        """
[[sources]]
id = "missing-pkg"
name = "missing-pkg"
version = "1.0"
filename = "missing-1.0.tar.xz"
urls = ["https://example.org/missing-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/missing-1.0.tar.xz"
provenance_verified_at = "2026-12-02"

[[sources]]
id = "unpinned-pkg"
name = "unpinned-pkg"
version = "1.0"
filename = "unpinned-1.0.tar.xz"
urls = ["https://example.org/unpinned-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
""",
    )

    report = verify_sources(manifest, sources_dir)
    assert report.passed is False
    assert report.failed_count == 2
    reasons = {r.id: r.reason for r in report.results}
    assert reasons["missing-pkg"].startswith("MISSING_FILE")
    assert reasons["unpinned-pkg"].startswith("UNPINNED_SHA256")


def test_symlink_escape_in_sources_dir_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources_dir = tmp_path / "sources"
    sources_dir.mkdir()
    outside = tmp_path / "outside.tar.xz"
    payload = b"outside file"
    outside.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    link = sources_dir / "evil-1.0.tar.xz"
    try:
        link.symlink_to(outside)
    except OSError:
        monkeypatch.setattr(os.path, "islink", lambda p: Path(p) == link)
        monkeypatch.setattr(os, "readlink", lambda p: str(outside))

    manifest = _write_sources_lock(
        tmp_path / "sources.lock",
        f"""
[[sources]]
id = "evil"
name = "evil"
version = "1.0"
filename = "evil-1.0.tar.xz"
urls = ["https://example.org/evil-1.0.tar.xz"]
license = "MIT"
verification_status = "pinned"
sha256 = "{digest}"
signature_type = "none"
signature_url = ""
provenance_method = "manual-diff-audit"
provenance_reference = "https://example.org/demo-1.0.tar.xz"
provenance_verified_at = "2026-12-02"
""",
    )

    report = verify_sources(manifest, sources_dir)
    assert report.passed is False
    assert report.results[0].reason.startswith("PATH_ESCAPE")


def test_parse_gpg_status_cases() -> None:
    subkey_fp = "1111111111111111111111111111111111111111"
    primary_fp = "2222222222222222222222222222222222222222"
    wrong_fp = "3333333333333333333333333333333333333333"
    ok_out = (
        "[GNUPG:] GOODSIG ABC123 Example Key\n"
        f"[GNUPG:] VALIDSIG {subkey_fp} 2026-01-01 1767225600 0 4 0 1 8 00 {primary_fp}"
    )
    assert parse_gpg_status(ok_out)[0] is True
    assert parse_gpg_status(ok_out, expected_fingerprint=subkey_fp)[0] is True
    assert parse_gpg_status(ok_out, expected_fingerprint=primary_fp)[0] is True

    fp_mismatch_ok, fp_mismatch_msg = parse_gpg_status(ok_out, expected_fingerprint=wrong_fp)
    assert fp_mismatch_ok is False
    assert "fingerprint mismatch" in fp_mismatch_msg

    # EXPKEYSIG: fails closed by default; passes only with allow_expired_key=True and sig_ts < key_exp_ts
    expkey_out = (
        "[GNUPG:] KEYEXPIRED 1786801958\n"
        "[GNUPG:] EXPKEYSIG 71112AB16CB33B3A Maintainer <m@example.org>\n"
        f"[GNUPG:] VALIDSIG {primary_fp} 2024-11-27 1732722193 0 4 0 17 2 00 {primary_fp}"
    )
    assert parse_gpg_status(expkey_out, expected_fingerprint=primary_fp)[0] is False
    ok_exp, msg_exp = parse_gpg_status(
        expkey_out, expected_fingerprint=primary_fp, allow_expired_key=True
    )
    assert ok_exp is True
    assert msg_exp == "VALID_SIGNATURE_EXPIRED_KEY"

    # Key expired BEFORE signing (1700000000 <= 1732722193) must still fail!
    exp_before_out = (
        "[GNUPG:] KEYEXPIRED 1700000000\n"
        "[GNUPG:] EXPKEYSIG 71112AB16CB33B3A Maintainer <m@example.org>\n"
        f"[GNUPG:] VALIDSIG {primary_fp} 2024-11-27 1732722193 0 4 0 17 2 00 {primary_fp}"
    )
    assert (
        parse_gpg_status(exp_before_out, expected_fingerprint=primary_fp, allow_expired_key=True)[0]
        is False
    )

    # REVKEYSIG always fails even with allow_expired_key=True
    rev_out = (
        "[GNUPG:] REVKEYSIG 71112AB16CB33B3A Maintainer <m@example.org>\n"
        f"[GNUPG:] VALIDSIG {primary_fp} 2024-11-27 1732722193 0 4 0 17 2 00 {primary_fp}"
    )
    assert parse_gpg_status(rev_out, expected_fingerprint=primary_fp, allow_expired_key=True)[0] is False

    assert parse_gpg_status("[GNUPG:] GOODSIG ABC123 Example")[0] is False
    assert parse_gpg_status("[GNUPG:] BADSIG ABC123 Example")[0] is False
    assert parse_gpg_status("[GNUPG:] NO_PUBKEY ABC123")[0] is False
    assert parse_gpg_status("[GNUPG:] ERRSIG ABC123")[0] is False
    assert parse_gpg_status("[GNUPG:] EXPSIG ABC123")[0] is False


def test_fetch_sources_rejects_http_and_path_traversal(tmp_path: Path) -> None:
    sources_dir = tmp_path / "sources"
    manifest = _write_sources_lock(
        tmp_path / "sources.lock",
        """
[[sources]]
id = "insecure"
name = "insecure"
version = "1.0"
filename = "insecure-1.0.tar.xz"
urls = ["http://insecure.example.org/insecure-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""

[[sources]]
id = "escape"
name = "escape"
version = "1.0"
filename = "../escape-1.0.tar.xz"
urls = ["https://example.org/escape-1.0.tar.xz"]
license = "MIT"
verification_status = "pending-pin"
sha256 = ""
signature_type = "none"
signature_url = ""
""",
    )
    report = fetch_sources(manifest, sources_dir)
    assert report.passed is False
    assert report.failed_count == 2
    msgs = {item.id: item.message for item in report.items}
    assert "non-HTTPS" in msgs["insecure"]
    assert msgs["escape"].startswith("PATH_ESCAPE")


def test_verify_gpg_signature_fails_when_gpg_missing_or_keyring_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "a.tar.xz"
    sig = tmp_path / "a.tar.xz.sig"
    archive.write_bytes(b"data")
    sig.write_bytes(b"sig")
    keyring = tmp_path / "keyrings"
    keyring.mkdir()

    # Empty keyring fails when gpg is simulated available.
    ok_empty, msg_empty = verify_gpg_signature(
        archive, sig, "gpg-detached", keyring, gpg_binary="gpg"
    )
    assert ok_empty is False
    assert "GPG_KEYRING_EMPTY" in msg_empty

    # Missing gpg binary fails cleanly.
    monkeypatch.setattr("furrbyte_build.verify.shutil.which", lambda _: None)
    ok_no_gpg, msg_no_gpg = verify_gpg_signature(archive, sig, "gpg-detached", keyring)
    assert ok_no_gpg is False
    assert "GPG_UNAVAILABLE" in msg_no_gpg


def test_verify_tar_sign_handles_closed_stdin_in_communicate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import lzma
    from furrbyte_build import verify as verify_mod

    archive = tmp_path / "linux-6.18.10.tar.xz"
    sig = tmp_path / "linux-6.18.10.tar.sign"
    with lzma.open(archive, "wb") as fh:
        fh.write(b"fake-uncompressed-tar-stream")
    sig.write_bytes(b"fake-sign")
    fp = "647F28654894E3BD457199BE38DBBDC86092693E"

    class _FakeStdin:
        def __init__(self) -> None:
            self.closed = False
            self.received = bytearray()

        def write(self, data: bytes) -> int:
            self.received.extend(data)
            return len(data)

        def close(self) -> None:
            self.closed = True

    class _FakePopen:
        def __init__(self, *args, **kwargs) -> None:
            self.stdin = _FakeStdin()
            self.returncode = 0

        def communicate(self) -> tuple[bytes, bytes]:
            if self.stdin is not None and self.stdin.closed:
                raise ValueError("flush of closed file")
            status = (
                f"[GNUPG:] GOODSIG 38DBBDC86092693E Greg\n"
                f"[GNUPG:] VALIDSIG {fp} 2026-02-01 1770000000 0 4 0 1 8 00 {fp}\n"
            ).encode("utf-8")
            return status, b""

        def kill(self) -> None:
            pass

        def wait(self) -> int:
            return self.returncode

    monkeypatch.setattr(verify_mod.subprocess, "Popen", _FakePopen)
    ok, msg = verify_mod._verify_with_prepared_homedir(
        archive, sig, "gpg-tar-sign", "gpg", str(tmp_path), expected_fingerprint=fp
    )
    assert ok is True
    assert msg == "VALID_SIGNATURE"

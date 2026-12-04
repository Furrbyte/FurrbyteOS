"""Fail-closed SHA-256, isolated GNUPGHOME GPG verification, and safe HTTPS source fetching."""

from __future__ import annotations

import bz2
import contextlib
import gzip
import hashlib
import lzma
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import BinaryIO

from furrbyte_build.manifest import load_sources_lock
from furrbyte_build.models import (
    ArtifactVerification,
    CheckStatus,
    FetchItem,
    FetchReport,
    SourceEntry,
    VerificationReport,
)
from furrbyte_build.workspace import PathEscapeError, safe_resolve_under

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_FINGERPRINT_RE = re.compile(r"^[0-9A-F]{40}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VALID_PROVENANCE_METHODS = {
    "gpg-detached",
    "gpg-tar-sign",
    "pypi-api-sha256",
    "cpan-sha256",
    "upstream-cross-verified",
    "manual-diff-audit",
}
_CHUNK_SIZE = 1024 * 1024


def compute_sha256(file_path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 digest using 1 MiB streaming reads."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def extract_gpg_fingerprints(status_output: str) -> list[str]:
    """Extract 40-char uppercase OpenPGP fingerprints from VALIDSIG status lines."""
    fps: list[str] = []
    for raw_line in status_output.splitlines():
        line = raw_line.strip()
        if "[GNUPG:] VALIDSIG " not in line:
            continue
        parts = line.split()
        # Format: [GNUPG:] VALIDSIG <sig_fp> <date> <ts> <exp> <ver> <res> <pk> <hash> <class> [<primary_fp>]
        if len(parts) >= 3 and _FINGERPRINT_RE.match(parts[2].upper()):
            fp = parts[2].upper()
            if fp not in fps:
                fps.append(fp)
        if len(parts) >= 12 and _FINGERPRINT_RE.match(parts[11].upper()):
            primary_fp = parts[11].upper()
            if primary_fp not in fps:
                fps.append(primary_fp)
    return fps


def parse_gpg_status(
    status_output: str,
    expected_fingerprint: str = "",
    *,
    allow_expired_key: bool = False,
) -> tuple[bool, str]:
    """Parse `gpg --status-fd 1` output; requires VALIDSIG, GOODSIG (or audited EXPKEYSIG), and fingerprint match."""
    lines = [line.strip() for line in status_output.splitlines() if line.strip()]
    has_goodsig = False
    has_expkeysig = False
    has_validsig = False
    sig_timestamps: list[int] = []
    key_exp_timestamps: list[int] = []

    for line in lines:
        if "[GNUPG:] REVKEYSIG" in line:
            return False, "SIGNATURE_INVALID: REVKEYSIG (signing key revoked)"
        if "[GNUPG:] EXPSIG" in line:
            return False, "SIGNATURE_INVALID: EXPSIG (signature expired)"
        if "[GNUPG:] BADSIG" in line:
            return False, "SIGNATURE_INVALID: BADSIG (signature mismatch)"
        if "[GNUPG:] NO_PUBKEY" in line:
            return False, "SIGNATURE_INVALID: NO_PUBKEY (signing key missing from keyring)"
        if "[GNUPG:] ERRSIG" in line:
            return False, f"SIGNATURE_INVALID: {line}"
        if "[GNUPG:] KEYEXPIRED " in line:
            parts = line.split()
            if len(parts) >= 3 and parts[2].isdigit():
                key_exp_timestamps.append(int(parts[2]))
        if "[GNUPG:] GOODSIG" in line:
            has_goodsig = True
        if "[GNUPG:] EXPKEYSIG" in line:
            has_expkeysig = True
        if "[GNUPG:] VALIDSIG " in line:
            has_validsig = True
            parts = line.split()
            if len(parts) >= 5 and parts[4].isdigit():
                sig_timestamps.append(int(parts[4]))

    if not has_validsig:
        if has_goodsig or has_expkeysig:
            return False, "SIGNATURE_INVALID: signature tag present without VALIDSIG"
        return False, "SIGNATURE_INVALID: missing GOODSIG and VALIDSIG tokens"

    if has_expkeysig:
        if not allow_expired_key:
            return False, "SIGNATURE_INVALID: EXPKEYSIG (signing key expired; allow_expired_key is false)"
        if not sig_timestamps or not key_exp_timestamps or max(key_exp_timestamps) <= max(sig_timestamps):
            return False, "SIGNATURE_INVALID: EXPKEYSIG key was already expired at signature timestamp"
    elif not has_goodsig:
        return False, "SIGNATURE_INVALID: missing GOODSIG and VALIDSIG tokens"

    if expected_fingerprint:
        expected_fp = expected_fingerprint.strip().upper()
        found_fps = extract_gpg_fingerprints(status_output)
        if expected_fp not in found_fps:
            return (
                False,
                f"SIGNATURE_INVALID: fingerprint mismatch (expected {expected_fp}, got {found_fps})",
            )

    return True, ("VALID_SIGNATURE_EXPIRED_KEY" if has_expkeysig else "VALID_SIGNATURE")


def _open_decompressed_tar(archive_path: Path) -> BinaryIO:
    """Return a binary stream of uncompressed tar data for kernel.org .tar.sign verification."""
    name = archive_path.name.lower()
    if name.endswith(".tar.xz") or name.endswith(".txz"):
        return lzma.open(archive_path, "rb")  # type: ignore[return-value]
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        return gzip.open(archive_path, "rb")  # type: ignore[return-value]
    if name.endswith(".tar.bz2") or name.endswith(".tbz2"):
        return bz2.open(archive_path, "rb")  # type: ignore[return-value]
    raise ValueError(f"Unsupported compressed tar format for gpg-tar-sign: {archive_path.name}")


def _normalize_gpg_path(path: str, gpg_bin: str) -> str:
    """Convert Windows drive paths to MSYS2 POSIX paths when invoking Git for Windows gpg.exe."""
    if os.name == "nt" and ("\\git\\usr\\bin\\" in gpg_bin.lower() or "/git/usr/bin/" in gpg_bin.lower()):
        if len(path) >= 3 and path[1] == ":" and path[2] in ("\\", "/"):
            return f"/{path[0].lower()}{path[2:].replace(chr(92), '/')}"
    return path


def _gpg_base_cmd(gpg_bin: str, tmp_home: str) -> list[str]:
    """Return hardened ephemeral GNUPGHOME invocation flags."""
    return [
        gpg_bin,
        "--homedir",
        _normalize_gpg_path(tmp_home, gpg_bin),
        "--batch",
        "--no-tty",
        "--trust-model",
        "always",
    ]


def _prepare_ephemeral_keyring(keyring_dir: Path, gpg_bin: str, tmp_home: str) -> tuple[bool, str]:
    """Import audited *.asc/*.gpg public keys from `keyring_dir` into an ephemeral GNUPGHOME."""
    if not keyring_dir.is_dir():
        return False, f"GPG_KEYRING_EMPTY: keyring directory does not exist: {keyring_dir}"

    key_files = sorted(
        p for p in keyring_dir.iterdir() if p.is_file() and p.suffix.lower() in (".asc", ".gpg")
    )
    if not key_files:
        return False, f"GPG_KEYRING_EMPTY: no *.asc or *.gpg public keys in {keyring_dir}"

    base_cmd = _gpg_base_cmd(gpg_bin, tmp_home)
    for key_file in key_files:
        imp = subprocess.run(
            [*base_cmd, "--import", _normalize_gpg_path(str(key_file), gpg_bin)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if imp.returncode != 0:
            return False, f"GPG_KEY_IMPORT_ERROR: failed importing {key_file.name}: {imp.stderr.strip()}"
    return True, "OK"


def _verify_with_prepared_homedir(
    archive_path: Path,
    sig_path: Path,
    signature_type: str,
    gpg_bin: str,
    tmp_home: str,
    expected_fingerprint: str = "",
    *,
    allow_expired_key: bool = False,
) -> tuple[bool, str]:
    """Verify `sig_path` against `archive_path` using an already-populated ephemeral GNUPGHOME."""
    base_cmd = _gpg_base_cmd(gpg_bin, tmp_home)
    sig_arg = _normalize_gpg_path(str(sig_path), gpg_bin)
    arch_arg = _normalize_gpg_path(str(archive_path), gpg_bin)

    if signature_type == "gpg-detached":
        proc = subprocess.run(
            [*base_cmd, "--status-fd", "1", "--verify", sig_arg, arch_arg],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        ok, msg = parse_gpg_status(
            proc.stdout,
            expected_fingerprint=expected_fingerprint,
            allow_expired_key=allow_expired_key,
        )
        if proc.returncode != 0 or not ok:
            return False, msg if not ok else f"SIGNATURE_INVALID: gpg exited {proc.returncode}"
        return True, msg

    if signature_type == "gpg-tar-sign":
        try:
            proc_stdin = subprocess.Popen(
                [*base_cmd, "--status-fd", "1", "--verify", sig_arg, "-"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            return False, f"GPG_UNAVAILABLE: failed launching gpg: {exc}"

        assert proc_stdin.stdin is not None
        try:
            with _open_decompressed_tar(archive_path) as stream:
                while True:
                    chunk = stream.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    proc_stdin.stdin.write(chunk)
        except (OSError, ValueError, lzma.LZMAError, EOFError) as exc:
            proc_stdin.kill()
            proc_stdin.wait()
            return False, f"SIGNATURE_INVALID: failed decompressing tar stream: {exc}"
        finally:
            try:
                if proc_stdin.stdin is not None:
                    proc_stdin.stdin.close()
            except OSError:
                pass
            # Python 3.13 Popen.communicate() flushes self.stdin unless cleared after manual close.
            proc_stdin.stdin = None

        stdout_bytes, _ = proc_stdin.communicate()
        stdout_text = stdout_bytes.decode("utf-8", errors="replace")
        ok, msg = parse_gpg_status(
            stdout_text,
            expected_fingerprint=expected_fingerprint,
            allow_expired_key=allow_expired_key,
        )
        if proc_stdin.returncode != 0 or not ok:
            return False, msg if not ok else f"SIGNATURE_INVALID: gpg exited {proc_stdin.returncode}"
        return True, msg

    return False, f"SIGNATURE_INVALID: unsupported signature_type '{signature_type}'"


def verify_gpg_signature(
    archive_path: Path,
    sig_path: Path,
    signature_type: str,
    keyring_dir: Path,
    gpg_binary: str | None = None,
    expected_fingerprint: str = "",
    *,
    allow_expired_key: bool = False,
) -> tuple[bool, str]:
    """Verify an upstream signature inside an ephemeral GNUPGHOME."""
    gpg_bin = gpg_binary or shutil.which("gpg")
    if not gpg_bin:
        return False, "GPG_UNAVAILABLE: 'gpg' binary not found on PATH"

    with tempfile.TemporaryDirectory(prefix="furrbyte-gnupg-") as tmp_home:
        prep_ok, prep_msg = _prepare_ephemeral_keyring(keyring_dir, gpg_bin, tmp_home)
        if not prep_ok:
            return False, prep_msg
        return _verify_with_prepared_homedir(
            archive_path,
            sig_path,
            signature_type,
            gpg_bin,
            tmp_home,
            expected_fingerprint=expected_fingerprint,
            allow_expired_key=allow_expired_key,
        )


def _find_signature_file(sources_dir: Path, entry: SourceEntry) -> Path | None:
    """Resolve expected detached signature filename safely beneath `sources_dir`."""
    sig_filename = Path(entry.signature_url).name if entry.signature_url else ""
    candidates = []
    if sig_filename:
        candidates.append(sig_filename)
    if entry.signature_type == "gpg-detached":
        candidates.extend([f"{entry.filename}.sig", f"{entry.filename}.asc"])

    for cand in candidates:
        cand_path = safe_resolve_under(sources_dir, cand)
        if cand_path.is_file():
            return cand_path
    return None


def _validate_entry_provenance(entry: SourceEntry) -> str | None:
    """Return an error reason string if pinned entry provenance metadata is incomplete."""
    if entry.provenance_method not in _VALID_PROVENANCE_METHODS:
        return (
            f"INVALID_PROVENANCE: invalid provenance_method {entry.provenance_method!r} "
            f"(expected one of {sorted(_VALID_PROVENANCE_METHODS)})"
        )
    if not entry.provenance_reference.strip():
        return "INVALID_PROVENANCE: provenance_reference must be non-empty"
    if not _DATE_RE.match(entry.provenance_verified_at):
        return "INVALID_PROVENANCE: provenance_verified_at must match YYYY-MM-DD"
    if entry.signature_type != "none" and not _FINGERPRINT_RE.match(entry.gpg_fingerprint):
        return "INVALID_PROVENANCE: signed source requires 40-char uppercase hex gpg_fingerprint"
    return None


class _HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("Source redirect must use HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def stage_verified_inputs(source_dir: Path, destination: Path, entries) -> None:
    """Copy the exact bytes that recipes will consume, then verify the private copy."""
    destination.mkdir(exist_ok=True)
    for entry in entries:
        staged = safe_resolve_under(destination, entry.filename)
        if not staged.exists():
            shutil.copyfile(safe_resolve_under(source_dir, entry.filename), staged)
        if compute_sha256(staged) != entry.sha256:
            raise ValueError(f"staged source hash mismatch: {entry.filename}")


def _download_https_file(url: str, dest_path: Path, timeout: int = 60) -> int:
    """Stream `url` (HTTPS only) to a `.part` temp file and atomically replace `dest_path`."""
    if not url.startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS URL: {url!r}")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(f".{dest_path.name}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "FurrbyteBuild/0.1"})
    bytes_written = 0
    try:
        with urllib.request.build_opener(_HTTPSRedirect()).open(req, timeout=timeout) as resp, open(part_path, "wb") as out:
            while True:
                chunk = resp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                bytes_written += len(chunk)
        os.replace(part_path, dest_path)
        return bytes_written
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise


def fetch_sources(
    sources_path: Path,
    sources_dir: Path,
    *,
    include_signatures: bool = True,
    force: bool = False,
    timeout: int = 60,
) -> FetchReport:
    """Download declared upstream archives and detached signatures over HTTPS safely."""
    try:
        schema_version, entries = load_sources_lock(sources_path)
    except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError) as exc:
        return FetchReport(
            passed=False,
            sources_dir=str(sources_dir),
            total=1,
            succeeded_count=0,
            failed_count=1,
            items=[
                FetchItem(
                    id="manifest",
                    filename=sources_path.name,
                    url="",
                    status=CheckStatus.FAIL,
                    message=f"Failed to load {sources_path}: {exc}",
                )
            ],
        )

    if schema_version != 1:
        return FetchReport(
            passed=False,
            sources_dir=str(sources_dir),
            total=1,
            succeeded_count=0,
            failed_count=1,
            items=[
                FetchItem(
                    id="manifest",
                    filename=sources_path.name,
                    url="",
                    status=CheckStatus.FAIL,
                    message=f"Unsupported schema_version={schema_version!r}",
                )
            ],
        )

    sources_dir.mkdir(parents=True, exist_ok=True)
    items: list[FetchItem] = []

    for entry in entries:
        try:
            dest_file = safe_resolve_under(sources_dir, entry.filename)
        except PathEscapeError as exc:
            items.append(
                FetchItem(
                    id=entry.id,
                    filename=entry.filename,
                    url=entry.urls[0] if entry.urls else "",
                    status=CheckStatus.FAIL,
                    message=f"PATH_ESCAPE: {exc}",
                )
            )
            continue

        if dest_file.is_file() and not force:
            items.append(
                FetchItem(
                    id=entry.id,
                    filename=entry.filename,
                    url=entry.urls[0] if entry.urls else "",
                    status=CheckStatus.PASS,
                    message="Already present (skipped download)",
                    bytes_written=dest_file.stat().st_size,
                )
            )
        else:
            downloaded = False
            last_err = "No HTTPS URLs available"
            used_url = ""
            for url in entry.urls:
                used_url = url
                try:
                    nbytes = _download_https_file(url, dest_file, timeout=timeout)
                    items.append(
                        FetchItem(
                            id=entry.id,
                            filename=entry.filename,
                            url=url,
                            status=CheckStatus.PASS,
                            message="Downloaded over HTTPS",
                            bytes_written=nbytes,
                        )
                    )
                    downloaded = True
                    break
                except (ValueError, OSError, urllib.error.URLError) as exc:
                    last_err = str(exc)

            if not downloaded:
                items.append(
                    FetchItem(
                        id=entry.id,
                        filename=entry.filename,
                        url=used_url,
                        status=CheckStatus.FAIL,
                        message=f"DOWNLOAD_ERROR: {last_err}",
                    )
                )
                continue

        if include_signatures and entry.signature_type != "none" and entry.signature_url:
            sig_name = Path(entry.signature_url).name
            try:
                sig_dest = safe_resolve_under(sources_dir, sig_name)
            except PathEscapeError as exc:
                items.append(
                    FetchItem(
                        id=f"{entry.id}.sig",
                        filename=sig_name,
                        url=entry.signature_url,
                        status=CheckStatus.FAIL,
                        message=f"PATH_ESCAPE: {exc}",
                    )
                )
                continue

            if sig_dest.is_file() and not force:
                items.append(
                    FetchItem(
                        id=f"{entry.id}.sig",
                        filename=sig_name,
                        url=entry.signature_url,
                        status=CheckStatus.PASS,
                        message="Signature already present (skipped download)",
                        bytes_written=sig_dest.stat().st_size,
                    )
                )
            else:
                try:
                    nbytes = _download_https_file(entry.signature_url, sig_dest, timeout=timeout)
                    items.append(
                        FetchItem(
                            id=f"{entry.id}.sig",
                            filename=sig_name,
                            url=entry.signature_url,
                            status=CheckStatus.PASS,
                            message="Downloaded signature over HTTPS",
                            bytes_written=nbytes,
                        )
                    )
                except (ValueError, OSError, urllib.error.URLError) as exc:
                    items.append(
                        FetchItem(
                            id=f"{entry.id}.sig",
                            filename=sig_name,
                            url=entry.signature_url,
                            status=CheckStatus.FAIL,
                            message=f"SIGNATURE_DOWNLOAD_ERROR: {exc}",
                        )
                    )

    succeeded = sum(1 for item in items if item.status == CheckStatus.PASS)
    failed = len(items) - succeeded
    return FetchReport(
        passed=len(items) > 0 and failed == 0,
        sources_dir=str(sources_dir),
        total=len(items),
        succeeded_count=succeeded,
        failed_count=failed,
        items=items,
    )


def verify_sources(
    sources_path: Path,
    sources_dir: Path,
    *,
    verify_signatures: bool = True,
    keyring_dir: Path | None = None,
    gpg_binary: str | None = None,
) -> VerificationReport:
    """Fail-closed SHA-256, provenance, and optional GPG signature verification."""
    manifest_errors: list[str] = []
    try:
        schema_version, entries = load_sources_lock(sources_path)
        if schema_version != 1:
            manifest_errors.append(f"Unsupported sources.lock schema_version={schema_version!r}")
    except (OSError, tomllib.TOMLDecodeError, ValueError, TypeError) as exc:
        return VerificationReport(
            passed=False,
            sources_dir=str(sources_dir),
            verify_signatures=verify_signatures,
            total=0,
            passed_count=0,
            failed_count=0,
            results=[],
            manifest_errors=[f"Failed to load {sources_path}: {exc}"],
        )

    results: list[ArtifactVerification] = []
    effective_keyring = keyring_dir or (sources_path.parent / "keyrings")

    gpg_bin: str | None = None
    prep_error: str | None = None
    prepared_home: str | None = None

    with contextlib.ExitStack() as stack:
        if verify_signatures and any(e.signature_type != "none" for e in entries):
            gpg_bin = gpg_binary or shutil.which("gpg")
            if not gpg_bin:
                prep_error = "GPG_UNAVAILABLE: 'gpg' binary not found on PATH"
            else:
                tmp_dir = stack.enter_context(tempfile.TemporaryDirectory(prefix="furrbyte-gnupg-"))
                prep_ok, prep_msg = _prepare_ephemeral_keyring(effective_keyring, gpg_bin, tmp_dir)
                if not prep_ok:
                    prep_error = prep_msg
                else:
                    prepared_home = tmp_dir

        for entry in entries:
            if entry.verification_status != "pinned" or not _SHA256_RE.match(entry.sha256):
                results.append(
                    ArtifactVerification(
                        id=entry.id,
                        filename=entry.filename,
                        status=CheckStatus.FAIL,
                        reason="UNPINNED_SHA256: source checksum is not pinned",
                        expected_sha256=entry.sha256,
                    )
                )
                continue

            prov_err = _validate_entry_provenance(entry)
            if prov_err is not None:
                results.append(
                    ArtifactVerification(
                        id=entry.id,
                        filename=entry.filename,
                        status=CheckStatus.FAIL,
                        reason=prov_err,
                        expected_sha256=entry.sha256,
                    )
                )
                continue

            try:
                resolved_file = safe_resolve_under(sources_dir, entry.filename)
            except PathEscapeError as exc:
                results.append(
                    ArtifactVerification(
                        id=entry.id,
                        filename=entry.filename,
                        status=CheckStatus.FAIL,
                        reason=f"PATH_ESCAPE: {exc}",
                        expected_sha256=entry.sha256,
                    )
                )
                continue

            if not resolved_file.is_file():
                results.append(
                    ArtifactVerification(
                        id=entry.id,
                        filename=entry.filename,
                        status=CheckStatus.FAIL,
                        reason="MISSING_FILE: artifact does not exist in sources_dir",
                        expected_sha256=entry.sha256,
                    )
                )
                continue

            actual_sha = compute_sha256(resolved_file)
            if actual_sha != entry.sha256:
                results.append(
                    ArtifactVerification(
                        id=entry.id,
                        filename=entry.filename,
                        status=CheckStatus.FAIL,
                        reason="SHA256_MISMATCH: computed digest does not match manifest",
                        expected_sha256=entry.sha256,
                        actual_sha256=actual_sha,
                    )
                )
                continue

            sig_status = "skipped"
            if verify_signatures:
                if entry.signature_type == "none":
                    sig_status = "none-declared"
                else:
                    try:
                        sig_path = _find_signature_file(sources_dir, entry)
                    except PathEscapeError as exc:
                        results.append(
                            ArtifactVerification(
                                id=entry.id,
                                filename=entry.filename,
                                status=CheckStatus.FAIL,
                                reason=f"PATH_ESCAPE: {exc}",
                                expected_sha256=entry.sha256,
                                actual_sha256=actual_sha,
                                signature_status="path-escape",
                            )
                        )
                        continue

                    if sig_path is None:
                        results.append(
                            ArtifactVerification(
                                id=entry.id,
                                filename=entry.filename,
                                status=CheckStatus.FAIL,
                                reason="MISSING_SIGNATURE: signature file missing in sources_dir",
                                expected_sha256=entry.sha256,
                                actual_sha256=actual_sha,
                                signature_status="missing",
                            )
                        )
                        continue

                    if prep_error is not None or prepared_home is None or gpg_bin is None:
                        sig_ok, sig_msg = False, (prep_error or "GPG_UNAVAILABLE")
                    else:
                        sig_ok, sig_msg = _verify_with_prepared_homedir(
                            resolved_file,
                            sig_path,
                            entry.signature_type,
                            gpg_bin,
                            prepared_home,
                            expected_fingerprint=entry.gpg_fingerprint,
                            allow_expired_key=entry.allow_expired_key,
                        )
                    if not sig_ok:
                        results.append(
                            ArtifactVerification(
                                id=entry.id,
                                filename=entry.filename,
                                status=CheckStatus.FAIL,
                                reason=sig_msg,
                                expected_sha256=entry.sha256,
                                actual_sha256=actual_sha,
                                signature_status="invalid",
                            )
                        )
                        continue
                    sig_status = "verified"

            results.append(
                ArtifactVerification(
                    id=entry.id,
                    filename=entry.filename,
                    status=CheckStatus.PASS,
                    reason="Verified SHA-256" + (" and GPG signature" if sig_status == "verified" else ""),
                    expected_sha256=entry.sha256,
                    actual_sha256=actual_sha,
                    signature_status=sig_status,
                )
            )

    passed_count = sum(1 for r in results if r.status == CheckStatus.PASS)
    failed_count = len(results) - passed_count
    all_passed = len(manifest_errors) == 0 and len(results) > 0 and failed_count == 0

    return VerificationReport(
        passed=all_passed,
        sources_dir=str(sources_dir),
        verify_signatures=verify_signatures,
        total=len(results),
        passed_count=passed_count,
        failed_count=failed_count,
        results=results,
        manifest_errors=manifest_errors,
    )

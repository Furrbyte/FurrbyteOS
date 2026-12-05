"""External build workspace isolation and path-safety enforcement."""

from __future__ import annotations

import json
import ntpath
import os
import platform
import posixpath
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from furrbyte_build.models import WorkspaceValidationResult

FORBIDDEN_POSIX_PREFIXES: tuple[str, ...] = (
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib64",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
)

FORBIDDEN_WINDOWS_PREFIXES: tuple[str, ...] = (
    "c:\\",
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
)

WORKSPACE_SUBDIRS: tuple[str, ...] = (
    "sources",
    "toolchain",
    "build",
    "staging",
    "rootfs",
    "artifacts",
    "logs",
    "cache",
    "manifests",
    "tmp",
)

_WINDOWS_DRIVE_RE = re.compile(r"^[a-zA-Z]:[\\/]")


class PathEscapeError(ValueError):
    """Raised when a relative path attempts traversal or escapes its base directory."""


def safe_resolve_under(base_dir: Path, relative_name: str) -> Path:
    """Resolve `relative_name` strictly beneath `base_dir`, rejecting escapes and symlinks."""
    if not relative_name or "\x00" in relative_name:
        raise PathEscapeError("Relative path must be non-empty and free of NUL bytes.")

    win_rel = PureWindowsPath(relative_name)
    if Path(relative_name).is_absolute() or win_rel.is_absolute() or relative_name.startswith("/"):
        raise PathEscapeError(f"Absolute path not permitted under base directory: {relative_name!r}")

    parts = Path(relative_name).parts
    if ".." in parts or ".." in win_rel.parts:
        raise PathEscapeError(f"Parent traversal '..' not permitted: {relative_name!r}")

    base_resolved = base_dir.resolve()
    raw_candidate = base_resolved / relative_name

    # Check intermediate symlink targets directly before resolving in case of broken links.
    if os.path.islink(raw_candidate):
        link_target = Path(os.readlink(raw_candidate))
        target_resolved = (
            link_target.resolve()
            if link_target.is_absolute()
            else (raw_candidate.parent / link_target).resolve()
        )
        if not target_resolved.is_relative_to(base_resolved) or target_resolved == base_resolved:
            raise PathEscapeError(
                f"Symlink {raw_candidate} escapes base directory {base_resolved} -> {target_resolved}"
            )

    candidate = raw_candidate.resolve()
    if not candidate.is_relative_to(base_resolved) or candidate == base_resolved:
        raise PathEscapeError(
            f"Resolved path {candidate} escapes base directory {base_resolved}"
        )
    return candidate


def _is_posix_style(raw_path: str, effective_os: str) -> bool:
    """Return True if path should be evaluated using POSIX path rules."""
    if raw_path.startswith("/") and not _WINDOWS_DRIVE_RE.match(raw_path):
        return True
    return effective_os != "Windows" and not _WINDOWS_DRIVE_RE.match(raw_path)


def _is_windows_style(raw_path: str, effective_os: str) -> bool:
    """Return True if path should be evaluated using Windows path rules."""
    return bool(_WINDOWS_DRIVE_RE.match(raw_path)) or (
        effective_os == "Windows" and not raw_path.startswith("/")
    )


def _norm_posix(raw_path: str) -> str:
    """Normalize POSIX path without touching host filesystem drive mappings."""
    norm = posixpath.normpath(raw_path)
    return "/" if norm == "/" else norm.rstrip("/")


def _norm_windows(raw_path: str) -> str:
    """Normalize Windows path case-insensitively."""
    norm = ntpath.normpath(raw_path).lower()
    if re.match(r"^[a-z]:\\?$", norm):
        return f"{norm[0]}:\\"
    return norm.rstrip("\\")


def _check_forbidden_system_paths(raw_ws: str, effective_os: str, errors: list[str]) -> None:
    """Append an error if `raw_ws` targets a forbidden host OS directory."""
    if _is_posix_style(raw_ws, effective_os):
        norm = _norm_posix(raw_ws)
        for prefix in FORBIDDEN_POSIX_PREFIXES:
            if prefix == "/":
                if norm == "/":
                    errors.append("Workspace path '/' is a forbidden host root path.")
                    return
            elif norm == prefix or norm.startswith(prefix + "/"):
                errors.append(f"Workspace path '{norm}' lies inside forbidden POSIX system path '{prefix}'.")
                return
        return

    if _is_windows_style(raw_ws, effective_os):
        norm_win = _norm_windows(raw_ws)
        if re.match(r"^[a-z]:\\$", norm_win):
            errors.append(f"Workspace path '{raw_ws}' cannot be a Windows drive root.")
            return
        for prefix in FORBIDDEN_WINDOWS_PREFIXES:
            if prefix.endswith("\\"):
                if norm_win == prefix:
                    errors.append(f"Workspace path '{raw_ws}' is a forbidden Windows root path.")
                    return
            elif norm_win == prefix or norm_win.startswith(prefix + "\\"):
                errors.append(
                    f"Workspace path '{raw_ws}' lies inside forbidden Windows system path '{prefix}'."
                )
                return


def _nearest_existing_dir(path: Path) -> Path | None:
    """Walk up parents to find the nearest existing directory for disk usage queries."""
    current = path
    while True:
        if current.exists():
            return current
        parent = current.parent
        if parent == current:
            return None
        current = parent


def _safe_disk_free_bytes(path: Path) -> int | None:
    """Query free disk bytes on `path` or its nearest existing ancestor, returning None on failure."""
    target = _nearest_existing_dir(path)
    if target is None:
        return None
    try:
        return shutil.disk_usage(target).free
    except OSError:
        return None


def validate_workspace(
    workspace: Path,
    repo_root: Path,
    *,
    min_free_gib: float = 40.0,
    allow_root: bool = False,
    os_name: str | None = None,
    uid: int | None = None,
    free_bytes: int | None = None,
) -> WorkspaceValidationResult:
    """Validate that `workspace` is isolated outside Git, outside host OS paths, and non-root."""
    effective_os = os_name or platform.system()
    raw_ws = str(workspace)
    raw_repo = str(repo_root)
    errors: list[str] = []
    warnings: list[str] = []

    if not raw_ws.strip():
        errors.append("Workspace path cannot be empty.")

    # Reject root UID on POSIX hosts unless explicitly overridden for controlled tests.
    effective_uid = uid
    if effective_uid is None and effective_os != "Windows" and hasattr(os, "getuid"):
        effective_uid = os.getuid()
        if effective_uid == 0 and effective_os == "Linux":
            # Rootless Podman maps namespace uid 0 to the invoking host user.
            # Keep rejecting host root and maps that contain host uid 0.
            try:
                ranges = [tuple(map(int, line.split())) for line in Path("/proc/self/uid_map").read_text().splitlines()]
                if ranges and all(outside > 0 for _, outside, _ in ranges):
                    effective_uid = next(outside for inside, outside, _ in ranges if inside == 0)
            except (OSError, ValueError, StopIteration):
                pass
    if effective_os != "Windows" and effective_uid == 0 and not allow_root:
        errors.append("Refusing workspace operations as host root (uid == 0).")

    posix_mode = _is_posix_style(raw_ws, effective_os)
    win_mode = _is_windows_style(raw_ws, effective_os)

    if posix_mode:
        if not raw_ws.startswith("/"):
            errors.append(f"Workspace path must be absolute: {raw_ws!r}")
        else:
            _check_forbidden_system_paths(raw_ws, effective_os, errors)
    elif win_mode:
        if not PureWindowsPath(raw_ws).is_absolute():
            errors.append(f"Workspace path must be absolute: {raw_ws!r}")
        else:
            _check_forbidden_system_paths(raw_ws, effective_os, errors)
    elif not workspace.is_absolute():
        errors.append(f"Workspace path must be absolute: {raw_ws!r}")

    # Resolve native paths for repository overlap & home-root checks when path matches host OS style.
    same_style_as_host = (platform.system() == "Windows" and win_mode) or (
        platform.system() != "Windows" and posix_mode
    )
    if same_style_as_host:
        ws_resolved = workspace.resolve()
        if str(ws_resolved) != str(workspace):
            _check_forbidden_system_paths(str(ws_resolved), effective_os, errors)
        repo_resolved = repo_root.resolve()
        home_resolved = Path.home().resolve()

        if ws_resolved == home_resolved:
            errors.append(
                f"Workspace path '{ws_resolved}' cannot be the user home root; use a dedicated subdirectory."
            )
        if ws_resolved == repo_resolved:
            errors.append(f"Workspace path '{ws_resolved}' cannot be the Git repository root.")
        elif ws_resolved.is_relative_to(repo_resolved):
            errors.append(
                f"Workspace path '{ws_resolved}' must live outside Git repository '{repo_resolved}'."
            )
        elif repo_resolved.is_relative_to(ws_resolved):
            errors.append(
                f"Workspace path '{ws_resolved}' cannot be an ancestor of Git repository '{repo_resolved}'."
            )
        ws_display = str(ws_resolved)
        repo_display = str(repo_resolved)
    else:
        # Cross-OS path validation (e.g. unit testing POSIX paths on Windows).
        if posix_mode and _is_posix_style(raw_repo, effective_os):
            ws_norm = _norm_posix(raw_ws)
            repo_norm = _norm_posix(raw_repo)
            if ws_norm == repo_norm or ws_norm.startswith(repo_norm + "/"):
                errors.append(
                    f"Workspace path '{ws_norm}' must live outside Git repository '{repo_norm}'."
                )
            elif repo_norm.startswith(ws_norm + "/"):
                errors.append(
                    f"Workspace path '{ws_norm}' cannot be an ancestor of Git repository '{repo_norm}'."
                )
        ws_display = raw_ws
        repo_display = raw_repo

    measured_free = free_bytes if free_bytes is not None else (
        _safe_disk_free_bytes(workspace) if same_style_as_host else None
    )
    min_free_bytes = int(min_free_gib * (1024**3))
    if measured_free is not None and measured_free < min_free_bytes:
        free_gib = measured_free / (1024**3)
        warnings.append(
            f"Free space on workspace volume ({free_gib:.1f} GiB) is below recommended {min_free_gib:.1f} GiB."
        )

    return WorkspaceValidationResult(
        valid=len(errors) == 0,
        workspace_path=ws_display,
        repo_root=repo_display,
        errors=errors,
        warnings=warnings,
        free_bytes=measured_free,
    )


def build_sanitized_env_profile(workspace: Path) -> dict[str, str]:
    """Return the deterministic sanitized environment variable profile for M1 builds."""
    ws = workspace.resolve()
    lfs_root = ws / "rootfs"
    tools_root = lfs_root / "tools"
    return {
        "HOME": str(ws / "tmp"),
        "TERM": "xterm-256color",
        "PS1": r"\u:\w\$ ",
        "LC_ALL": "POSIX",
        "LFS": str(lfs_root),
        "LFS_TGT": "x86_64-furrbyte-linux-gnu",
        "FURRBYTE_TGT": "x86_64-furrbyte-linux-gnu",
        "FURRBYTE_WORKSPACE": str(ws),
        "FURRBYTE_SYSROOT": str(lfs_root),
        "FURRBYTE_TOOLS": str(tools_root),
        "FURRBYTE_STAGING": str(ws / "staging"),
        "FURRBYTE_CACHE": str(ws / "cache"),
        "CONFIG_SITE": str(lfs_root / "usr" / "share" / "config.site"),
        "PATH": f"{tools_root / 'bin'}:/usr/bin:/bin",
    }


def init_workspace(
    workspace: Path,
    repo_root: Path,
    *,
    min_free_gib: float = 40.0,
    allow_root: bool = False,
    os_name: str | None = None,
    uid: int | None = None,
    free_bytes: int | None = None,
) -> WorkspaceValidationResult:
    """Validate `workspace` and, if valid, create isolated subdirs and workspace-manifest.json."""
    result = validate_workspace(
        workspace,
        repo_root,
        min_free_gib=min_free_gib,
        allow_root=allow_root,
        os_name=os_name,
        uid=uid,
        free_bytes=free_bytes,
    )
    if not result.valid:
        return result

    ws_resolved = workspace.resolve()
    for subdir in WORKSPACE_SUBDIRS:
        (ws_resolved / subdir).mkdir(parents=True, exist_ok=True)

    env_profile = build_sanitized_env_profile(ws_resolved)
    manifest_file = ws_resolved / "manifests" / "workspace-manifest.json"
    manifest_payload = {
        "schema_version": 1,
        "initialized_at_utc": datetime.now(timezone.utc).isoformat(),
        "workspace_path": str(ws_resolved),
        "repo_root": str(repo_root.resolve()),
        "subdirectories": list(WORKSPACE_SUBDIRS),
        "sanitized_env": env_profile,
    }
    manifest_file.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8", newline="\n")

    result.initialized = True
    result.manifest_path = str(manifest_file)
    result.env_profile = env_profile
    return result

"""Unit tests for furrbyte_build.workspace isolation and path-safety checks."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from furrbyte_build.workspace import (
    WORKSPACE_SUBDIRS,
    PathEscapeError,
    init_workspace,
    safe_resolve_under,
    validate_workspace,
)


def test_rejects_workspace_inside_repo_or_repo_root(tmp_path: Path) -> None:
    repo = tmp_path / "FurrbyteOS"
    repo.mkdir()

    res_root = validate_workspace(repo, repo)
    assert res_root.valid is False
    assert any("repository root" in err.lower() for err in res_root.errors)

    res_child = validate_workspace(repo / "workspace", repo)
    assert res_child.valid is False
    assert any("outside git repository" in err.lower() for err in res_child.errors)

    res_parent = validate_workspace(tmp_path, repo)
    assert res_parent.valid is False
    assert any("ancestor" in err.lower() for err in res_parent.errors)


@pytest.mark.parametrize("bad_posix", ["/", "/etc", "/etc/furrbyte", "/usr", "/usr/local/ws", "/boot"])
def test_rejects_forbidden_posix_paths(bad_posix: str) -> None:
    result = validate_workspace(
        Path(bad_posix),
        Path("/home/dev/FurrbyteOS"),
        os_name="Linux",
        uid=1000,
    )
    assert result.valid is False
    assert result.errors


@pytest.mark.parametrize("bad_win", ["C:\\", "C:\\Windows", "C:\\Windows\\Temp\\ws", "C:\\Program Files\\ws"])
def test_rejects_forbidden_windows_paths(bad_win: str) -> None:
    result = validate_workspace(
        Path(bad_win),
        Path("D:\\repos\\FurrbyteOS"),
        os_name="Windows",
    )
    assert result.valid is False
    assert result.errors


def test_rejects_posix_root_uid(tmp_path: Path) -> None:
    result = validate_workspace(
        Path("/var/tmp/furrbyte-ws"),
        Path("/home/dev/FurrbyteOS"),
        os_name="Linux",
        uid=0,
    )
    assert result.valid is False
    assert any("uid == 0" in err for err in result.errors)


def test_safe_resolve_under_blocks_traversal_and_symlink_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "sources"
    base.mkdir()
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(PathEscapeError):
        safe_resolve_under(base, "../outside-secret.txt")

    with pytest.raises(PathEscapeError):
        safe_resolve_under(base, "/etc/passwd")

    with pytest.raises(PathEscapeError):
        safe_resolve_under(base, "C:\\Windows\\System32\\cmd.exe")

    link = base / "escape-link.tar.xz"
    try:
        link.symlink_to(outside)
    except OSError:
        # Windows without Developer Mode blocks symlink creation (WinError 1314);
        # exercise the exact symlink-escape guard deterministically.
        monkeypatch.setattr(os.path, "islink", lambda p: Path(p) == link)
        monkeypatch.setattr(os, "readlink", lambda p: str(outside))

    with pytest.raises(PathEscapeError):
        safe_resolve_under(base, "escape-link.tar.xz")


def test_init_workspace_succeeds_outside_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    ws = tmp_path / "furrbyte-ws"

    result = init_workspace(ws, repo, min_free_gib=1.0, free_bytes=100 * 1024**3)

    assert result.valid is True
    assert result.initialized is True
    assert result.errors == []
    for subdir in (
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
    ):
        assert subdir in WORKSPACE_SUBDIRS
        assert (ws / subdir).is_dir()

    assert result.manifest_path is not None
    manifest_data = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest_data["sanitized_env"]["LC_ALL"] == "POSIX"
    assert manifest_data["sanitized_env"]["LFS"] == str(ws.resolve() / "rootfs")
    assert manifest_data["sanitized_env"]["LFS_TGT"] == "x86_64-furrbyte-linux-gnu"
    assert manifest_data["sanitized_env"]["FURRBYTE_TGT"] == "x86_64-furrbyte-linux-gnu"
    assert manifest_data["sanitized_env"]["FURRBYTE_TOOLS"] == str(ws.resolve() / "rootfs" / "tools")
    assert str(ws.resolve() / "rootfs" / "tools" / "bin") in manifest_data["sanitized_env"]["PATH"]
    assert manifest_data["sanitized_env"]["FURRBYTE_STAGING"] == str(ws.resolve() / "staging")
    assert manifest_data["sanitized_env"]["FURRBYTE_CACHE"] == str(ws.resolve() / "cache")

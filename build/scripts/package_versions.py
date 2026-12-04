"""Select .fur archives by the name, epoch, version and release in their metadata."""

import filecmp
import re
import subprocess
import tomllib
from pathlib import Path


def version_key(version: str, release: int) -> tuple:
    epoch, separator, upstream = version.partition(":")
    if not separator:
        upstream, epoch = epoch, "0"
    parts = []
    for token in re.findall(r"~|[0-9]+|[A-Za-z]+", upstream):
        if token == "~":
            parts.append((-1, ""))
        elif token.isdigit():
            parts.append((2, int(token)))
        else:
            parts.append((1, token))
    return int(epoch), (*parts, (0, "")), release


def latest_archives(paths) -> dict[str, Path]:
    latest = {}
    for path in paths:
        header = subprocess.check_output(["tar", "--occurrence=1", "-xOf", str(path), ".FURINFO.toml"])
        info = tomllib.loads(header.decode())
        name = info["name"]
        key = version_key(info["version"], info["release"])
        if name not in latest or key > latest[name][0]:
            latest[name] = (key, path)
        elif key == latest[name][0] and latest[name][1] != path:
            if not filecmp.cmp(path, latest[name][1], shallow=False):
                raise ValueError(f"Different archives for the same package version: {path} and {latest[name][1]}")
    return {name: path for name, (_, path) in latest.items()}

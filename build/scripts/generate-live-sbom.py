#!/usr/bin/env python3
"""Verify the exact signed .fur archives and boot/installer artifacts embedded in a Furrbyte Live ISO and emit SPDX."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any


def build_artifact_spdx_package(
    *,
    spdx_id: str,
    name: str,
    version: str,
    filename: str,
    sha256: str,
    license_declared: str,
) -> dict[str, Any]:
    """Construct an SPDX-2.3 package entry for a Live ISO boot/runtime artifact."""
    return {
        "SPDXID": spdx_id,
        "name": name,
        "versionInfo": version,
        "packageFileName": filename,
        "downloadLocation": "NOASSERTION",
        "filesAnalyzed": False,
        "checksums": [{"algorithm": "SHA256", "checksumValue": sha256}],
        "licenseDeclared": license_declared,
        "licenseConcluded": "NOASSERTION",
        "copyrightText": "NOASSERTION",
    }


def collect_iso_artifact_packages(
    *,
    iso_extract_root: Path,
    build_report: dict[str, Any],
    installer_bin: Path | None = None,
    unsquashfs_cmd: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build SPDX packages for the booted squashfs, kernel, initramfs, GRUB EFI binary, and installer binary."""
    kernel_release = str(build_report.get("kernel_release", "unknown"))
    iso_version = str(build_report.get("build_id") or build_report.get("source_date_epoch") or "unknown")
    artifacts_spec = (
        ("SPDXRef-Artifact-live-squashfs", "furrbyte-live-squashfs", iso_version, "live/filesystem.squashfs", "NOASSERTION"),
        ("SPDXRef-Artifact-live-kernel", "furrbyte-live-kernel", kernel_release, "live/vmlinuz", "GPL-2.0-only"),
        ("SPDXRef-Artifact-live-initramfs", "furrbyte-live-initramfs", iso_version, "live/initramfs.img", "GPL-2.0-or-later AND Apache-2.0"),
        ("SPDXRef-Artifact-grub-efi", "furrbyte-live-grub-efi", iso_version, "EFI/BOOT/BOOTX64.EFI", "GPL-3.0-or-later"),
    )
    entries: list[dict[str, Any]] = []
    for spdx_id, pkg_name, ver, rel_path, lic in artifacts_spec:
        fpath = iso_extract_root / rel_path
        if not fpath.is_file():
            raise RuntimeError(f"Missing required Live ISO boot artifact: /{rel_path}")
        with fpath.open("rb") as fh:
            digest = file_digest(fh, "sha256").hexdigest()
        entries.append(
            build_artifact_spdx_package(
                spdx_id=spdx_id,
                name=pkg_name,
                version=ver,
                filename=f"/{rel_path}",
                sha256=digest,
                license_declared=lic,
            )
        )

    # Resolve installer binary SHA-256: prefer direct extraction from filesystem.squashfs,
    # falling back to explicit --installer-bin or recorded installer_sha256 in the build report.
    installer_sha256 = ""
    sqfs_path = iso_extract_root / "live/filesystem.squashfs"
    if unsquashfs_cmd and sqfs_path.is_file():
        with tempfile.TemporaryDirectory(prefix="furrbyte-sbom-inst-") as inst_tmp:
            inst_dir = Path(inst_tmp) / "sq"
            proc = subprocess.run(
                [*unsquashfs_cmd, "-no-xattrs", "-d", str(inst_dir), str(sqfs_path), "usr/bin/furrbyte-installer"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
            )
            extracted_inst = inst_dir / "usr/bin/furrbyte-installer"
            if proc.returncode == 0 and extracted_inst.is_file():
                with extracted_inst.open("rb") as fh:
                    installer_sha256 = file_digest(fh, "sha256").hexdigest()
    if not installer_sha256 and installer_bin is not None and installer_bin.is_file():
        with installer_bin.open("rb") as fh:
            installer_sha256 = file_digest(fh, "sha256").hexdigest()
    if not installer_sha256:
        installer_sha256 = str(build_report.get("installer_sha256", "")).strip()
    if not installer_sha256:
        raise RuntimeError(
            "Unable to determine SHA-256 of embedded usr/bin/furrbyte-installer (provide --installer-bin, unsquashfs, or installer_sha256 in build report)"
        )
    entries.append(
        build_artifact_spdx_package(
            spdx_id="SPDXRef-Artifact-furrbyte-installer",
            name="furrbyte-installer",
            version=iso_version,
            filename="/live/filesystem.squashfs#/usr/bin/furrbyte-installer",
            sha256=installer_sha256,
            license_declared="Apache-2.0",
        )
    )
    return entries


def build_spdx_document(
    *,
    iso_name: str,
    iso_sha256: str,
    packages: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble the complete SPDX-2.3 JSON document and assert unique SPDXIDs."""
    if len({package["SPDXID"] for package in packages}) != len(packages):
        raise RuntimeError("Duplicate SPDX identifiers in package inventory")
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": iso_name,
        "documentNamespace": f"https://furrbyte.org/sbom/{iso_sha256}",
        "creationInfo": {
            "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "creators": ["Tool: Furrbyte Live ISO package and artifact inventory"],
            "comment": (
                "Inventory of the booted Live ISO artifacts (squashfs, kernel, initramfs, GRUB EFI binary, "
                "and installer binary) alongside all signed .fur archives embedded in /packages."
            ),
        },
        "packages": packages,
        "relationships": [
            {
                "spdxElementId": "SPDXRef-DOCUMENT",
                "relationshipType": "DESCRIBES",
                "relatedSpdxElement": package["SPDXID"],
            }
            for package in packages
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--installer-bin", type=Path, default=None)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    iso = args.iso.resolve()
    build = json.loads(iso.with_suffix(".json").read_text(encoding="utf-8"))
    with iso.open("rb") as image:
        iso_sha256 = file_digest(image, "sha256").hexdigest()
    if iso_sha256 != build["iso_sha256"]:
        raise RuntimeError("ISO SHA-256 differs from the build report")
    loader = workspace / "work/rootfs-m2-rust/usr/lib"
    verify = [
        loader / "ld-linux-x86-64.so.2", "--inhibit-cache", "--library-path", loader,
        workspace / "artifacts/m3/furpkg", "verify",
    ]
    pubkey = workspace / "keys/dev-pkg.pub"
    xorriso = workspace / "artifacts/m9/xorriso-root/bin/xorriso"
    allowed_privileged = {"shadow", "util-linux", "dbus", "polkit", "linux-pam", "sudo", "fuse3"}

    unsquashfs_cmd: list[str] | None = None
    host_unsquashfs = shutil.which("unsquashfs")
    if host_unsquashfs:
        unsquashfs_cmd = [host_unsquashfs]
    elif (workspace / "work/rootfs-m2-rust/usr/bin/unsquashfs").is_file():
        unsquashfs_cmd = [
            str(loader / "ld-linux-x86-64.so.2"), "--inhibit-cache", "--library-path", str(loader),
            str(workspace / "work/rootfs-m2-rust/usr/bin/unsquashfs"),
        ]

    installer_candidate = args.installer_bin.resolve() if args.installer_bin else (workspace / "artifacts/m8/furrbyte-installer")

    with tempfile.TemporaryDirectory(dir=workspace / "tmp", prefix="m10-sbom-") as name:
        extract_root = Path(name)
        payload = extract_root / "packages"
        (extract_root / "live").mkdir(parents=True, exist_ok=True)
        (extract_root / "EFI/BOOT").mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                xorriso, "-osirrox", "on", "-indev", iso,
                "-extract", "/packages", payload,
                "-extract", "/live/filesystem.squashfs", extract_root / "live/filesystem.squashfs",
                "-extract", "/live/vmlinuz", extract_root / "live/vmlinuz",
                "-extract", "/live/initramfs.img", extract_root / "live/initramfs.img",
                "-extract", "/EFI/BOOT/BOOTX64.EFI", extract_root / "EFI/BOOT/BOOTX64.EFI",
            ],
            check=True,
        )
        archives = sorted(payload.glob("*.fur"))
        if len(archives) != build["embedded_packages_count"]:
            raise RuntimeError("ISO package count differs from the build report")

        artifact_packages = collect_iso_artifact_packages(
            iso_extract_root=extract_root,
            build_report=build,
            installer_bin=installer_candidate if installer_candidate.is_file() else None,
            unsquashfs_cmd=unsquashfs_cmd,
        )

        def inspect(archive: Path) -> dict[str, Any]:
            pkg_name = archive.stem.rsplit("-", 3)[0]
            options = ["--allow-privileged-bits"] if pkg_name in allowed_privileged else []
            proc = subprocess.run(
                [*verify, archive, "--pubkey", pubkey, "--json", *options],
                stdout=subprocess.PIPE,
                check=True,
            )
            data = json.loads(proc.stdout)
            info = data["info"]
            expected_name = f"{info['name']}-{info['version']}-{info['release']}-{info['architecture']}.fur"
            if data["signature"] is None or archive.name != expected_name:
                raise RuntimeError(f"Archive name or signature does not match the metadata on {archive.name}")
            return {
                "SPDXID": f"SPDXRef-Package-{pkg_name.replace('+', '.').replace('_', '.')}",
                "name": pkg_name,
                "versionInfo": f"{info['version']}-{info['release']}",
                "packageFileName": archive.name,
                "downloadLocation": "NOASSERTION",
                "filesAnalyzed": False,
                "checksums": [{"algorithm": "SHA256", "checksumValue": data["archive_sha256"]}],
                "licenseDeclared": {"Upstream": "NOASSERTION"}.get(info["license"], info["license"]),
                "licenseConcluded": "NOASSERTION",
                "copyrightText": "NOASSERTION",
            }

        with ThreadPoolExecutor(max_workers=4) as pool:
            fur_packages = list(pool.map(inspect, archives))

    packages = [*artifact_packages, *fur_packages]
    doc = build_spdx_document(iso_name=iso.stem, iso_sha256=iso_sha256, packages=packages)
    out = iso.with_suffix(".spdx.json")
    out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"{len(packages)} signed ISO packages & artifacts verified in {out}")


if __name__ == "__main__":
    main()

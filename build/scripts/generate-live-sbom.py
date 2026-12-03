#!/usr/bin/env python3
"""Verify the exact signed .fur archives embedded in a Furrbyte Live ISO and emit SPDX."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import tempfile

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--iso', type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    iso = args.iso.resolve()
    build = json.loads(iso.with_suffix('.json').read_text())
    with iso.open('rb') as image:
        iso_sha256 = file_digest(image, 'sha256').hexdigest()
    if iso_sha256 != build['iso_sha256']:
        raise RuntimeError('ISO SHA-256 differs from the build report')
    loader = workspace / 'work/rootfs-m2-rust/usr/lib'
    verify = [
        loader / 'ld-linux-x86-64.so.2', '--inhibit-cache', '--library-path', loader,
        workspace / 'artifacts/m3/furpkg', 'verify',
    ]
    pubkey = workspace / 'keys/dev-pkg.pub'
    xorriso = workspace / 'artifacts/m9/xorriso-root/bin/xorriso'
    allowed_privileged = {'shadow', 'util-linux', 'dbus', 'polkit', 'linux-pam', 'sudo', 'fuse3'}
    with tempfile.TemporaryDirectory(dir=workspace / 'tmp', prefix='m10-sbom-') as name:
        payload = Path(name) / 'packages'
        subprocess.run([xorriso, '-osirrox', 'on', '-indev', iso, '-extract', '/packages', payload], check=True)
        archives = sorted(payload.glob('*.fur'))
        if len(archives) != build['embedded_packages_count']:
            raise RuntimeError('ISO package count differs from the build report')

        def inspect(archive):
            name = archive.stem.rsplit('-', 3)[0]
            options = ['--allow-privileged-bits'] if name in allowed_privileged else []
            proc = subprocess.run([*verify, archive, '--pubkey', pubkey, '--json', *options], stdout=subprocess.PIPE, check=True)
            data = json.loads(proc.stdout)
            info = data['info']
            expected_name = f"{info['name']}-{info['version']}-{info['release']}-{info['architecture']}.fur"
            if data['signature'] is None or archive.name != expected_name:
                raise RuntimeError(f'Archive name or signature does not match the metadata on {archive.name}')
            return {
                'SPDXID': f'SPDXRef-Package-{name.replace("+", ".").replace("_", ".")}',
                'name': name,
                'versionInfo': f"{info['version']}-{info['release']}",
                'packageFileName': archive.name,
                'downloadLocation': 'NOASSERTION',
                'filesAnalyzed': False,
                'checksums': [{'algorithm': 'SHA256', 'checksumValue': data['archive_sha256']}],
                'licenseDeclared': {'Upstream': 'NOASSERTION'}.get(info['license'], info['license']),
                'licenseConcluded': 'NOASSERTION',
                'copyrightText': 'NOASSERTION',
            }

        with ThreadPoolExecutor(max_workers=4) as pool:
            packages = list(pool.map(inspect, archives))

    if len({package['SPDXID'] for package in packages}) != len(packages):
        raise RuntimeError('Duplicate SPDX identifiers in package inventory')

    doc = {
        'spdxVersion': 'SPDX-2.3',
        'dataLicense': 'CC0-1.0',
        'SPDXID': 'SPDXRef-DOCUMENT',
        'name': iso.stem,
        'documentNamespace': f'https://furrbyte.org/sbom/{iso_sha256}',
        'creationInfo': {
            'created': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'creators': ['Tool: Furrbyte Live ISO package inventory'],
            'comment': 'Inventory of the signed .fur archives extracted from the ISO. Archive payload files were not annotated for individual licenses.',
        },
        'packages': packages,
        'relationships': [
            {'spdxElementId': 'SPDXRef-DOCUMENT', 'relationshipType': 'DESCRIBES', 'relatedSpdxElement': package['SPDXID']}
            for package in packages
        ],
    }
    out = iso.with_suffix('.spdx.json')
    out.write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
    print(f'{len(packages)} signed ISO packages verified in {out}')

if __name__ == '__main__':
    main()

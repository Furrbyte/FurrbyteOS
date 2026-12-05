#!/usr/bin/env bash
# Assemble the native toolchain from immutable package inputs on a fresh runner.
set -euo pipefail
ws=$(realpath -m "${1:?Usage: prepare-m2-base.sh WORKSPACE}")
lock=$(dirname "${BASH_SOURCE[0]}")/m2-base.sha256
mkdir -p "$ws/work" "$ws/sources" "$ws/artifacts/m3"
root=$ws/work/rootfs-m2-base
[[ ! -e "$root" ]]
temp=$(mktemp -d "$ws/work/ci-base.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
mkdir "$temp/root"
while read -r digest archive; do
    curl --fail --silent --show-error --retry 3 "https://repo.furrbyte.org/targets/$archive" -o "$temp/pkg"
    printf '%s  %s\n' "$digest" "$temp/pkg" | sha256sum --check --status
    tar --zstd --extract --file "$temp/pkg" --directory "$temp/root" \
        --strip-components=1 --no-same-owner --no-same-permissions \
        --exclude='data/usr/share/doc' --exclude='data/usr/share/man' --exclude='data/usr/lib/debug' data
done < "$lock"
mv -T "$temp/root" "$root"
cat > "$ws/artifacts/m3/furpkg" <<'EOF'
#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/../../work/rootfs-m2-base" && pwd)
exec "$root/usr/lib/ld-linux-x86-64.so.2" --library-path "$root/usr/lib" "$root/usr/bin/furpkg" "$@"
EOF
chmod +x "$ws/artifacts/m3/furpkg"

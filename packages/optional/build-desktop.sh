#!/usr/bin/env bash
set -euo pipefail

sources=$(realpath "${1:?Usage: build-desktop.sh SOURCE_DIR OUTPUT_DIR}")
mkdir -p "${2:?Usage: build-desktop.sh SOURCE_DIR OUTPUT_DIR}"
out=$(realpath "$2")
jobs=${JOBS:-4}
export SOURCE_DATE_EPOCH=1700000000
export LC_ALL=C

(
    cd "$sources"
    sha256sum --check <<'SUMS'
a3dc0872b1b39da34dc18ef1b944f0f11ffd37425d70ae04be679279f1cf43d2  libarchive-3.8.11.tar.xz
c40062022a1963c80573d48f6070792297cecd7c6bffe3aefcac0d8b9bee8913  libzip-1.12.1.tar.xz
97063f4f714ceb76ce02b9ed806c3177216b3a39f6ddd05980d2dbb3f8c7ca7a  ark-26.08.3.tar.xz
234817c21817d604da78e204bd040027a7dad390bd67ecd38cd819135f6d7736  kcalc-26.08.3.tar.xz
aaf6f9d1cc91e40b37498da1dee238fd2dd0b7f4304ad8ea9a354f8760fdef44  filelight-26.08.3.tar.xz
b7295c2869507f5be79b988434533a390f110a1794380c63887612bcbd50a6e9  kcharselect-26.08.3.tar.xz
SUMS
)

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"

build_cmake() {
    local name=$1 version=$2
    shift 2
    tar -xf "$sources/$name-$version.tar.xz" --no-same-owner
    cmake -S "$name-$version" -B "$name-build" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
        -DCMAKE_INSTALL_LIBDIR=lib -DKDE_INSTALL_LIBDIR=lib \
        -DCMAKE_SKIP_INSTALL_RPATH=ON -DBUILD_TESTING=OFF -DBUILD_DOC=OFF "$@"
    cmake --build "$name-build" --parallel "$jobs"
    DESTDIR="$out/$name" cmake --install "$name-build"
}

tar -xf "$sources/libarchive-3.8.11.tar.xz" --no-same-owner
(
    cd libarchive-3.8.11
    ./configure --prefix=/usr --disable-static
    make -j"$jobs"
    make DESTDIR="$out/libarchive" install
    install -Dm644 COPYING "$out/libarchive/usr/share/licenses/libarchive/COPYING"
)
build_cmake libzip 1.12.1 -DBUILD_EXAMPLES=OFF -DBUILD_REGRESS=OFF
install -Dm644 libzip-1.12.1/LICENSE "$out/libzip/usr/share/licenses/libzip/LICENSE"

(
    mkdir "$work/pkgconfig"
    sed "s|^prefix=/usr\$|prefix=$out/libzip/usr|" "$out/libzip/usr/lib/pkgconfig/libzip.pc" \
        > "$work/pkgconfig/libzip.pc"
    export PKG_CONFIG_PATH="$work/pkgconfig"
    build_cmake ark 26.08.3 \
        -DLibArchive_INCLUDE_DIR="$out/libarchive/usr/include" \
        -DLibArchive_LIBRARY="$out/libarchive/usr/lib/libarchive.so"
    test -e "$out/ark/usr/plugins/kerfuffle/kerfuffle_libzip.so"
)
for app in kcalc filelight kcharselect; do
    build_cmake "$app" 26.08.3
done
for app in ark kcalc filelight kcharselect; do
    mkdir -p "$out/$app/usr/share/licenses/$app"
    install -m644 "$app-26.08.3"/LICENSES/* "$out/$app/usr/share/licenses/$app/"
done

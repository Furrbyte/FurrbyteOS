#!/usr/bin/env bash
set -euo pipefail

sources=$(realpath "${1:?Usage: build.sh SOURCE_DIR OUTPUT_DIR}")
mkdir -p "${2:?Usage: build.sh SOURCE_DIR OUTPUT_DIR}"
out=$(realpath "$2")
jobs=${JOBS:-4}
export SOURCE_DATE_EPOCH=1700000000
export LC_ALL=C

(
    cd "$sources"
    sha256sum --check <<'SUMS'
71b8d6e8f5fe81f6c6d0d110e3892251f6ce76ed095abd315e26e6e1193af3af  jq-1.8.2.tar.gz
c02940f430841ecf158d5d9a50007afc4d5353c8678a2455003ca0b2c4e9f5ff  pciutils-3.15.0.tar.xz
20287d68fcd9ebb50a05ba0645a4af7583bd8dfc7307215ba121e4bc6d057aa1  usbutils-020.tar.xz
fea36f34f9156400209595e300840767ab1a385ede1dc7ee893015aea9c6dbaf  libusb-1.0.30.tar.bz2
f7e9383b8c0baa81b687e5b5eecc01beefaf1b19b64151d95ed61647fe7a315c  libevent-2.1.13-stable.tar.gz
7c60cae9a0e25288e2e24750aafc9e8800fc7fd4555e447e1b29ee4201cfb3bf  tmux-3.7c.tar.gz
SUMS
)

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
for archive in jq-1.8.2.tar.gz pciutils-3.15.0.tar.xz usbutils-020.tar.xz \
    libusb-1.0.30.tar.bz2 libevent-2.1.13-stable.tar.gz tmux-3.7c.tar.gz; do
    tar --extract --file "$sources/$archive" --no-same-owner
done

# Resolve dependent builds from staged libraries without installing into the builder.
mkdir "$work/pkgconfig"
export PKG_CONFIG_PATH="$work/pkgconfig"
stage_pkgconfig() {
    local name=$1
    for pc in "$out/$name/usr/lib/pkgconfig/"*.pc; do
        sed "s|^prefix=/usr\$|prefix=$out/$name/usr|" "$pc" > "$PKG_CONFIG_PATH/${pc##*/}"
    done
}
install_license() {
    local name=$1 file=$2
    install -Dm644 "$file" "$out/$name/usr/share/licenses/$name/${file##*/}"
}

(
    cd libusb-1.0.30
    ./configure --prefix=/usr --disable-static
    make -j"$jobs"
    make DESTDIR="$out/libusb" install
    install_license libusb COPYING
)
stage_pkgconfig libusb
(
    cd libevent-2.1.13-stable
    ./configure --prefix=/usr --disable-static --disable-samples
    make -j"$jobs"
    make DESTDIR="$out/libevent" install
    install_license libevent LICENSE
)
stage_pkgconfig libevent
(
    cd jq-1.8.2
    ./configure --prefix=/usr --with-oniguruma=builtin --disable-maintainer-mode --disable-shared
    make -j"$jobs"
    if ! make check; then
        cat test-suite.log >&2
        exit 1
    fi
    install -Dm755 jq "$out/jq/usr/bin/jq"
    install -Dm644 jq.1 "$out/jq/usr/share/man/man1/jq.1"
    install_license jq COPYING
    install -Dm644 vendor/oniguruma/COPYING "$out/jq/usr/share/licenses/jq/ONIGURUMA-COPYING"
)
(
    cd pciutils-3.15.0
    options=(PREFIX=/usr MANDIR=/usr/share/man IDSDIR=/usr/share/pciutils DNS=no)
    make -j"$jobs" "${options[@]}"
    make "${options[@]}" DESTDIR="$out/pciutils" install
    install_license pciutils COPYING
)
(
    cd usbutils-020
    meson setup build --prefix=/usr --libdir=lib --buildtype=release
    DESTDIR="$out/usbutils" meson install -C build
    for license in LICENSES/*; do
        install_license usbutils "$license"
    done
)
(
    cd tmux-3.7c
    ./configure --prefix=/usr
    make -j"$jobs"
    make DESTDIR="$out/tmux" install
    install_license tmux COPYING
)

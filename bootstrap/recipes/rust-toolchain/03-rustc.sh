#!/usr/bin/env bash
set -euo pipefail

# Target Rust 1.93.1 (rustc + cargo + rust-std) offline source bootstrap on Furrbyte x86_64
# using pinned stage0 1.92.0 compiler and bundled vendored dependencies.

STAGE0_PREFIX="${AUDIT_BUILD_DIR}/stage0"
SRC="${AUDIT_BUILD_DIR}/rustc-1.93.1-src"

rm -rf "$STAGE0_PREFIX" "$SRC" "${AUDIT_BUILD_DIR}/stage0-unpack"
mkdir -p "$STAGE0_PREFIX" "${AUDIT_BUILD_DIR}/stage0-unpack"

# 1. Install verified offline stage0 (1.92.0) into temporary build prefix
for pkg in rustc-1.92.0-x86_64-unknown-linux-gnu rust-std-1.92.0-x86_64-unknown-linux-gnu cargo-1.92.0-x86_64-unknown-linux-gnu; do
  tar -xf "${RUST_SOURCES_DIR}/${pkg}.tar.xz" -C "${AUDIT_BUILD_DIR}/stage0-unpack"
  "${AUDIT_BUILD_DIR}/stage0-unpack/${pkg}/install.sh" --prefix="$STAGE0_PREFIX" --disable-ldconfig
done
"${STAGE0_PREFIX}/bin/rustc" --version
"${STAGE0_PREFIX}/bin/cargo" --version

# 2. Extract verified rustc-1.93.1-src (includes vendor/ crates)
tar -xf "${RUST_SOURCES_DIR}/rustc-1.93.1-src.tar.xz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC"

cat > bootstrap.toml << EOF
change-id = 148795

[llvm]
targets = "X86"
download-ci-llvm = false
ninja = true
static-libstdcpp = false
link-shared = false

[build]
build-stage = 2
host = ["x86_64-unknown-linux-gnu"]
target = ["x86_64-unknown-linux-gnu"]
rustc = "${STAGE0_PREFIX}/bin/rustc"
cargo = "${STAGE0_PREFIX}/bin/cargo"
python = "/usr/bin/python3"
vendor = true
locked-deps = true
docs = false
compiler-docs = false
extended = true
tools = ["cargo"]

[install]
prefix = "/opt/rustc-1.93.1"
sysconfdir = "etc"

[rust]
channel = "stable"
debug = false
codegen-units = 16
lld = false
use-lld = false
rpath = false

[target.x86_64-unknown-linux-gnu]
cc = "/usr/bin/gcc"
cxx = "/usr/bin/g++"
ar = "/usr/bin/ar"
ranlib = "/usr/bin/ranlib"
linker = "/usr/bin/gcc"
EOF

export CARGO_HOME="${AUDIT_BUILD_DIR}/cargo-home"
mkdir -p "$CARGO_HOME"
export OPENSSL_DIR=/usr
export OPENSSL_NO_VENDOR=1
export PKG_CONFIG_PATH=/usr/lib/pkgconfig:/usr/share/pkgconfig

# 3. Compile and install completely offline
python3 x.py build -j "${JOBS}"
rm -rf /opt/rustc-1.93.1
env -u DESTDIR python3 x.py install
test -x /opt/rustc-1.93.1/bin/rustc
test -x /opt/rustc-1.93.1/bin/cargo

ln -sfnv rustc-1.93.1 /opt/rustc
cat > /etc/ld.so.conf.d/rustc.conf << "EOF"
/opt/rustc/lib
EOF
/usr/sbin/ldconfig

/opt/rustc/bin/rustc --version --verbose
/opt/rustc/bin/cargo --version --verbose

cd /
rm -rf "$SRC" "$STAGE0_PREFIX" "${AUDIT_BUILD_DIR}/stage0-unpack" "$CARGO_HOME"

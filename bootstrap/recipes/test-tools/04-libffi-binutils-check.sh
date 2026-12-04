#!/usr/bin/env bash
set -euo pipefail

# Execute previously skipped DejaGNU upstream suites for libffi 3.5.2 and binutils 2.46.0
# inside the isolated audit rootfs copy (does NOT overwrite system binaries outside /build).

OUT="/build/results"
mkdir -p "$OUT"

echo "=== Toolchain info ===" > "$OUT/env-info.txt"
env >> "$OUT/env-info.txt"
command -v runtest expect tclsh gcc g++ ld as >> "$OUT/env-info.txt"
runtest --version >> "$OUT/env-info.txt"

# 1. libffi-3.5.2 check
echo "=== [1/2] libffi-3.5.2 check ==="
SRC_FFI="${AUDIT_BUILD_DIR}/libffi-3.5.2"
rm -rf "$SRC_FFI"
tar -xf "${SOURCES_DIR}/libffi-3.5.2.tar.gz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC_FFI"
./configure --prefix=/usr --disable-static --with-gcc-arch=x86-64 > "$OUT/libffi-configure.log" 2>&1
make -j"${JOBS}" > "$OUT/libffi-build.log" 2>&1
set +e
make -k check > "$OUT/libffi-check.log" 2>&1
FFI_RC=$?
set -e
echo "FFI_RC=${FFI_RC}" >> "$OUT/libffi-check.log"
find "$SRC_FFI" -name "*.sum" -exec cp -v {} "$OUT/" \; || true
rm -rf "$SRC_FFI"

# 2. binutils-2.46.0 check
echo "=== [2/2] binutils-2.46.0 check ==="
SRC_BIN="${AUDIT_BUILD_DIR}/binutils-2.46.0"
rm -rf "$SRC_BIN"
tar -xf "${SOURCES_DIR}/binutils-2.46.0.tar.xz" -C "${AUDIT_BUILD_DIR}"
mkdir -p "${SRC_BIN}/build"
cd "${SRC_BIN}/build"
../configure \
  --prefix=/usr \
  --sysconfdir=/etc \
  --enable-ld=default \
  --enable-plugins \
  --enable-shared \
  --disable-werror \
  --enable-64-bit-bfd \
  --enable-new-dtags \
  --with-system-zlib \
  --enable-default-hash-style=gnu > "$OUT/binutils-configure.log" 2>&1
make -j"${JOBS}" tooldir=/usr > "$OUT/binutils-build.log" 2>&1
set +e
make -j"${JOBS}" -k check > "$OUT/binutils-check.log" 2>&1
BIN_RC=$?
set -e
echo "BIN_RC=${BIN_RC}" >> "$OUT/binutils-check.log"
mkdir -p "$OUT/binutils-sums"
find "${SRC_BIN}/build" -name "*.sum" -exec cp -v {} "$OUT/binutils-sums/" \;
find "${SRC_BIN}/build" -name "*.log" -path "*testsuite*" -exec cp -v --parents {} "$OUT/binutils-sums/" \; || true
rm -rf "$SRC_BIN"

python3 - << 'PY'
import json, re
from pathlib import Path

out = Path("/build/results")
ffi_text = (out / "libffi-check.log").read_text(encoding="utf-8", errors="replace")
ffi_counts = {}
for k, pat in (("expected_passes", r"# of expected passes\s+(\d+)"),
               ("unexpected_failures", r"# of unexpected failures\s+(\d+)"),
               ("expected_failures", r"# of expected failures\s+(\d+)"),
               ("unsupported", r"# of unsupported tests\s+(\d+)")):
    m = re.search(pat, ffi_text)
    ffi_counts[k] = int(m.group(1)) if m else 0
ffi_fails = [l.strip() for l in ffi_text.splitlines() if l.startswith("FAIL:")]
ffi_xpass = [l.strip() for l in ffi_text.splitlines() if l.startswith("XPASS:")]

bin_sums = {}
bin_fails = []
bin_xpass = []
for p in sorted((out / "binutils-sums").glob("*.sum")):
    txt = p.read_text(encoding="utf-8", errors="replace")
    c = {}
    for k, pat in (("expected_passes", r"# of expected passes\s+(\d+)"),
                   ("unexpected_failures", r"# of unexpected failures\s+(\d+)"),
                   ("unexpected_successes", r"# of unexpected successes\s+(\d+)"),
                   ("expected_failures", r"# of expected failures\s+(\d+)"),
                   ("unresolved", r"# of unresolved testcases\s+(\d+)"),
                   ("unsupported", r"# of unsupported tests\s+(\d+)")):
        m = re.search(pat, txt)
        if m:
            c[k] = int(m.group(1))
    bin_sums[p.name] = c
    for l in txt.splitlines():
        if l.startswith("FAIL:") or l.startswith("ERROR:"):
            bin_fails.append(f"{p.name}: {l.strip()}")
        elif l.startswith("XPASS:"):
            bin_xpass.append(f"{p.name}: {l.strip()}")

summary = {
    "libffi": {"counts": ffi_counts, "fails": ffi_fails, "xpass": ffi_xpass},
    "binutils": {"by_sum": bin_sums, "fails": bin_fails, "xpass": bin_xpass},
}
(out / "libffi-binutils-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
PY

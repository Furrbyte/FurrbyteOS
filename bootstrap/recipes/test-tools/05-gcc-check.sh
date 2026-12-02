#!/usr/bin/env bash
set -euo pipefail

# Execute previously skipped DejaGNU upstream suite for GCC 15.2.0 (LFS 13.0 Chapter 8.29)
# inside the isolated audit rootfs copy without modifying installed /usr binaries.

OUT="/build/results"
mkdir -p "$OUT"

SRC="${AUDIT_BUILD_DIR}/gcc-15.2.0"
rm -rf "$SRC"
tar -xf "${SOURCES_DIR}/gcc-15.2.0.tar.xz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC"
sed -i 's/char [*]q/const &/' libgomp/affinity-fmt.c
sed -e '/m64=/s/lib64/lib/' -i.orig gcc/config/i386/t-linux64

mkdir -p "${SRC}/build"
cd "${SRC}/build"
../configure \
  --prefix=/usr \
  LD=ld \
  --enable-languages=c,c++ \
  --enable-default-pie \
  --enable-default-ssp \
  --enable-host-pie \
  --disable-multilib \
  --disable-bootstrap \
  --disable-fixincludes \
  --with-system-zlib > "$OUT/gcc-configure.log" 2>&1

make -j"${JOBS}" > "$OUT/gcc-build.log" 2>&1

ulimit -s -H unlimited || true
chown -R tester "${SRC}"
set +e
su tester -s /bin/bash -c "export PATH=/usr/bin:/usr/sbin LC_ALL=POSIX; cd ${SRC}/build && make -j${JOBS} -k check" > "$OUT/gcc-check.log" 2>&1
GCC_RC=$?
set -e
echo "GCC_RC=${GCC_RC}" >> "$OUT/gcc-check.log"

../contrib/test_summary -t > "$OUT/gcc-test-summary.txt" 2>&1 || true
mkdir -p "$OUT/gcc-sums"
find "${SRC}/build" -name "*.sum" -exec cp -v {} "$OUT/gcc-sums/" \;
rm -rf "$SRC"

python3 - << 'PY'
import json, re
from pathlib import Path

out = Path("/build/results")
by_sum = {}
fails = []
xpass = []
for p in sorted((out / "gcc-sums").glob("*.sum")):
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
    by_sum[p.name] = c
    for l in txt.splitlines():
        if l.startswith("FAIL:") or l.startswith("ERROR:") or l.startswith("UNRESOLVED:"):
            fails.append(f"{p.name}: {l.strip()}")
        elif l.startswith("XPASS:"):
            xpass.append(f"{p.name}: {l.strip()}")

summary = {"by_sum": by_sum, "fail_count": len(fails), "fails": fails[:200], "xpass": xpass}
(out / "gcc-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print("GCC sums:", list(by_sum.keys()), "fails:", len(fails), "xpass:", len(xpass))
PY

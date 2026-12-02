#!/usr/bin/env bash
set -euo pipefail

# Audit and retest Stage 3 deviations (ACL, Attr, Perl, Tar, glibc 14 FAILs + 4 XPASS, systemd test-format-table)
# inside isolated audit rootfs (with final Coreutils 9.10 + Bash 5.3 + C.UTF-8) and prepare /build/qemu-payload.

OUT="/build/results/stage3-audit"
QEMU_PAY="/build/qemu-payload"
mkdir -p "$OUT" "$QEMU_PAY"/{attr,acl,perl,tar,systemd,glibc}

# 1. ACL 2.3.2 full retest after final Bash 5.3 + Coreutils 9.10
echo "=== [1/5] Retesting ACL 2.3.2 in chroot (after final Bash 5.3 + Coreutils 9.10) ==="
SRC_ACL="${AUDIT_BUILD_DIR}/acl-2.3.2"
rm -rf "$SRC_ACL"
tar -xf "${SOURCES_DIR}/acl-2.3.2.tar.xz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC_ACL"
./configure --prefix=/usr --disable-static --docdir=/usr/share/doc/acl-2.3.2 > "$OUT/acl-configure.log" 2>&1
make -j"${JOBS}" > "$OUT/acl-build.log" 2>&1
set +e
make check > "$OUT/acl-retest.log" 2>&1
ACL_RC=$?
set -e
if [ -f test-suite.log ]; then
  cp -f test-suite.log "$OUT/acl-test-suite.log"
fi
echo "ACL_RC=${ACL_RC}" >> "$OUT/acl-retest.log"
# Keep minimal test tree for QEMU root tests
cp -a test include "$QEMU_PAY/acl/" 2>/dev/null || cp -a test "$QEMU_PAY/acl/"
# Test attr-2.5.2 root/getfattr.test tree too
SRC_ATTR="${AUDIT_BUILD_DIR}/attr-2.5.2"
rm -rf "$SRC_ATTR"
tar -xf "${SOURCES_DIR}/attr-2.5.2.tar.gz" -C "${AUDIT_BUILD_DIR}"
cp -a "$SRC_ATTR/test" "$QEMU_PAY/attr/"
rm -rf "$SRC_ACL" "$SRC_ATTR"

# 2. Perl 5.42.0 isolated Pod-Usage + Net-Ping analysis
echo "=== [2/5] Retesting Perl 5.42.0 Pod-Usage & Net-Ping ==="
SRC_PERL="${AUDIT_BUILD_DIR}/perl-5.42.0"
rm -rf "$SRC_PERL"
tar -xf "${SOURCES_DIR}/perl-5.42.0.tar.xz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC_PERL"
export BUILD_ZLIB=False
export BUILD_BZIP2=0
sh Configure -des \
  -D prefix=/usr \
  -D vendorprefix=/usr \
  -D useshrplib \
  -D privlib=/usr/lib/perl5/5.42/core_perl \
  -D archlib=/usr/lib/perl5/5.42/core_perl \
  -D sitelib=/usr/lib/perl5/5.42/site_perl \
  -D sitearch=/usr/lib/perl5/5.42/site_perl \
  -D vendorlib=/usr/lib/perl5/5.42/vendor_perl \
  -D vendorarch=/usr/lib/perl5/5.42/vendor_perl \
  -D man1dir=/usr/share/man/man1 \
  -D man3dir=/usr/share/man/man3 \
  -D pager="/usr/bin/less -isR" \
  -D useshrplib \
  -D usethreads > "$OUT/perl-configure.log" 2>&1
make -j"${JOBS}" > "$OUT/perl-build.log" 2>&1
unset BUILD_ZLIB BUILD_BZIP2

set +e
(
  cd t
  echo "=== Pod-Usage pod2usage2.t as root (no /etc/less binary check) ==="
  ./perl -I../lib ../cpan/Pod-Usage/t/pod/pod2usage2.t
  echo "POD_ROOT_RC=$?"
  echo "=== Pod-Usage pod2usage2.t as unprivileged tester ==="
  chown -R tester "${SRC_PERL}/cpan/Pod-Usage"
  su tester -s /bin/bash -c "cd ${SRC_PERL}/t && ./perl -I../lib ../cpan/Pod-Usage/t/pod/pod2usage2.t"
  echo "POD_TESTER_RC=$?"
  echo "=== Net-Ping tests in userns chroot ==="
  for t in ../dist/Net-Ping/t/001_new.t ../dist/Net-Ping/t/110_icmp_inst.t ../dist/Net-Ping/t/500_ping_icmp.t ../dist/Net-Ping/t/520_icmp_ttl.t; do
    echo "--- $t ---"
    ./perl -I../lib "$t" || echo "EXIT=$?"
  done
) > "$OUT/perl-isolated.log" 2>&1
set -e
# Copy perl test runner & Net-Ping + Pod-Usage for QEMU guest test (root + furuser + real CAP_NET_RAW + /usr/bin/less)
mkdir -p "$QEMU_PAY/perl/t" "$QEMU_PAY/perl/cpan" "$QEMU_PAY/perl/dist"
cp -a "$SRC_PERL/lib" "$QEMU_PAY/perl/"
cp -a "$SRC_PERL/cpan/Pod-Usage" "$QEMU_PAY/perl/cpan/"
cp -a "$SRC_PERL/dist/Net-Ping" "$QEMU_PAY/perl/dist/"
cp -f "$SRC_PERL/perl" "$SRC_PERL/libperl.so"* "$QEMU_PAY/perl/" 2>/dev/null || cp -f "$SRC_PERL/perl" "$QEMU_PAY/perl/"
cp -a "$SRC_PERL/t/perl" "$SRC_PERL/t/Config.pm" "$QEMU_PAY/perl/t/" 2>/dev/null || true
rm -rf "$SRC_PERL"

# 3. Tar 1.35: extract tests 222 (xattr03) & 233 (capabs_raw01) wrapper script for QEMU
# (Running standalone tar against ext4 in QEMU directly mirrors testsuite xattr03 & capabs_raw01)
cat > "$QEMU_PAY/tar/run-tar-audit.sh" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
WORKDIR="$(mktemp -d /tmp/tar-audit.XXXXXX)"
trap 'rm -rf "$WORKDIR"' EXIT
cd "$WORKDIR"

echo "=== Tar xattr trusted.* (test 222 equivalent) ==="
mkdir dir
touch dir/file
setfattr -n trusted.furrbyte -v "ok" dir/file
tar --xattrs --xattrs-include='*' -cpf test.tar dir
mkdir out
tar --xattrs --xattrs-include='*' -xpf test.tar -C out
getfattr -n trusted.furrbyte out/dir/file | grep -q 'trusted.furrbyte="ok"'
echo "TAR_TRUSTED_XATTR_OK=1"

echo "=== Tar capabs security.capability (test 233 equivalent) ==="
cp /usr/bin/true ./capbin
setcap cap_net_raw+ep ./capbin
tar --xattrs --xattrs-include='security.capability' -cpf cap.tar ./capbin
mkdir outcap
tar --xattrs --xattrs-include='security.capability' -xpf cap.tar -C outcap
getcap outcap/capbin | grep -q 'cap_net_raw=ep'
echo "TAR_SECURITY_CAPABILITY_OK=1"
EOF
chmod +x "$QEMU_PAY/tar/run-tar-audit.sh"

# 4. Systemd 259.1: retest test-format-table under LC_ALL=C.UTF-8 + stage 7 failing test binaries for QEMU
echo "=== [3/5] Building systemd test binaries & retesting test-format-table under C.UTF-8 ==="
SRC_SD="${AUDIT_BUILD_DIR}/systemd-259.1"
rm -rf "$SRC_SD"
tar -xf "${SOURCES_DIR}/systemd-259.1.tar.gz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC_SD"
sed -e 's/GROUP="render"/GROUP="video"/' -e 's/GROUP="sgx", //' -i rules.d/50-udev-default.rules.in
mkdir -p build && cd build
meson setup .. \
  --prefix=/usr \
  --buildtype=release \
  -D default-dnssec=no \
  -D firstboot=false \
  -D install-tests=false \
  -D ldconfig=false \
  -D sysusers=false \
  -D rpmmacrosdir=no \
  -D homed=disabled \
  -D man=disabled \
  -D mode=release \
  -D pamconfdir=no \
  -D dev-kvm-mode=0660 \
  -D nobody-group=nogroup \
  -D sysupdate=disabled \
  -D ukify=disabled > "$OUT/systemd-configure.log" 2>&1

ninja -j"${JOBS}" \
  test-mount-util test-execute test-sd-device-monitor test-capability-util \
  test-format-table test-mountpoint-util test-sd-device systemd-executor > "$OUT/systemd-build-tests.log" 2>&1

set +e
{
  echo "--- LC_ALL=POSIX ---"
  LC_ALL=POSIX LD_LIBRARY_PATH="${SRC_SD}/build/src/shared" ./test-format-table
  echo "POSIX_RC=$?"
  echo "--- LC_ALL=C.UTF-8 ---"
  LC_ALL=C.UTF-8 LD_LIBRARY_PATH="${SRC_SD}/build/src/shared" ./test-format-table
  echo "UTF8_RC=$?"
} > "$OUT/systemd-format-table-retest.log" 2>&1
set -e

mkdir -p "$QEMU_PAY/systemd/src/shared" "$QEMU_PAY/systemd/src/core" "$QEMU_PAY/systemd/test"
cp -f test-mount-util test-execute test-sd-device-monitor test-capability-util \
  test-format-table test-mountpoint-util test-sd-device systemd-executor "$QEMU_PAY/systemd/"
cp -a src/shared/libsystemd-shared*.so* "$QEMU_PAY/systemd/src/shared/"
cp -a src/core/libsystemd-core*.so* "$QEMU_PAY/systemd/src/core/"
cp -a ../test/test-execute "$QEMU_PAY/systemd/test/" 2>/dev/null || true
rm -rf "$SRC_SD"

# 5. Glibc 2.43: build & run all 14 failing + 4 XPASS tests individually inside chroot (with Bash 5.3)
echo "=== [4/5] Building glibc 2.43 & running targeted audit on 14 FAILs + 4 XPASS ==="
SRC_GL="${AUDIT_BUILD_DIR}/glibc-2.43"
rm -rf "$SRC_GL"
tar -xf "${SOURCES_DIR}/glibc-2.43.tar.xz" -C "${AUDIT_BUILD_DIR}"
cd "$SRC_GL"
patch -Np1 -i "${SOURCES_DIR}/glibc-fhs-1.patch" > "$OUT/glibc-patch.log" 2>&1
mkdir -p "${SRC_GL}/build"
cd "${SRC_GL}/build"
echo "rootsbindir=/usr/sbin" > configparms
../configure \
  --prefix=/usr \
  --disable-werror \
  --disable-nscd \
  libc_cv_slibdir=/usr/lib \
  --enable-stack-protector=strong \
  --enable-kernel=5.4 > "$OUT/glibc-configure.log" 2>&1
make -j"${JOBS}" > "$OUT/glibc-build.log" 2>&1

# Targeted re-run of the 14 baseline FAIL + 4 XPASS glibc tests under native Bash 5.3 + Coreutils 9.10
TARGET_TESTS=(
  lint-makefiles
  elf/tst-ptrguard1 elf/tst-ptrguard1-static
  elf/tst-stackguard1 elf/tst-stackguard1-static
  io/tst-lchmod
  localedata/sort-test localedata/tst-fmon
  nptl/tst-stackguard1 nptl/tst-stackguard1-static
  posix/tst-dir posix/tst-spawn3 posix/tst-spawn3-pidfd
  support/tst-support_descriptors
  elf/tst-ifunc-isa-1 elf/tst-ifunc-isa-1-static
  elf/tst-ifunc-isa-2 elf/tst-ifunc-isa-2-static
)
{
  for t in "${TARGET_TESTS[@]}"; do
    echo "=== TEST: $t ==="
    if [ "$t" = "lint-makefiles" ]; then
      set +e
      make lint-makefiles
      echo "LINT_RC=$?"
      set -e
    else
      set +e
      make -j"${JOBS}" -k test t="$t"
      echo "MAKE_TEST_RC=$?"
      set -e
    fi
    if [ -f "${t}.test-result" ]; then
      echo "[result] $(cat "${t}.test-result")"
    fi
    if [ -f "${t}.out" ]; then
      head -n 60 "${t}.out"
    fi
  done
} > "$OUT/glibc-targeted-outputs.log" 2>&1

# Copy standalone binaries for live QEMU kernel testing
for b in elf/tst-ptrguard1 elf/tst-ptrguard1-static elf/tst-stackguard1 elf/tst-stackguard1-static \
         io/tst-lchmod nptl/tst-stackguard1 nptl/tst-stackguard1-static posix/tst-spawn3 posix/tst-spawn3-pidfd \
         posix/tst-dir support/tst-support_descriptors; do
  if [ -x "${SRC_GL}/build/${b}" ]; then
    mkdir -p "$QEMU_PAY/glibc/$(dirname "$b")"
    cp -f "${SRC_GL}/build/${b}" "$QEMU_PAY/glibc/${b}"
  fi
done
rm -rf "$SRC_GL"
echo "=== [5/5] Stage 3 audit chroot preparation complete ==="

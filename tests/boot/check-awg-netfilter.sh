#!/usr/bin/env bash
# Boot the candidate kernel with the installed distribution's nft binary.
set -euo pipefail

kernel=$(realpath "${1:?Usage: check-awg-netfilter.sh BZIMAGE FURRBYTE_ROOTFS}")
root=$(realpath "${2:?Missing Furrbyte rootfs}")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
guest=$work/initrd
mkdir -p "$guest"/{bin,lib64,usr/lib,proc,sys,dev}
loader="$root/usr/lib/ld-linux-x86-64.so.2"
cp -L "$loader" "$guest/lib64/ld-linux-x86-64.so.2"
for bin in usr/bin/bash usr/bin/mount usr/sbin/nft; do
    src="$root/$bin"
    cp -L "$src" "$guest/bin/${bin##*/}"
    deps=$("$loader" --library-path "$root/usr/lib" --list "$src")
    while read -r lib; do
        cp -L "$root/usr/lib/$lib" "$guest/usr/lib/$lib"
    done < <(awk '$2 == "=>" && $1 !~ /^\// {print $1}' <<<"$deps")
done
ln -s usr/lib "$guest/lib"

cat > "$guest/rules" <<'EOF'
table ip wg4 {
    chain preraw { type filter hook prerouting priority raw; ip daddr 192.0.2.1 fib saddr type != local drop; }
    chain premangle { type filter hook prerouting priority mangle; meta l4proto udp meta mark set ct mark; }
    chain postmangle { type filter hook postrouting priority mangle; meta l4proto udp mark 51820 ct mark set mark; }
}
table ip6 wg6 {
    chain preraw { type filter hook prerouting priority raw; ip6 daddr 2001:db8::1 fib saddr type != local drop; }
}
EOF
cat > "$guest/init" <<'EOF'
#!/bin/bash
set -eu
/bin/mount -t proc proc /proc
/bin/mount -t sysfs sys /sys
/bin/nft -f /rules
/bin/nft list ruleset
echo FURRBYTE_AWG_NETFILTER_PASS
echo o >/proc/sysrq-trigger
EOF
chmod +x "$guest/init"
(cd "$guest" && find . -print0 | cpio --null -o -H newc -R 0:0 2>/dev/null | gzip -1) > "$work/initrd.gz"
if ! timeout 90 qemu-system-x86_64 -machine q35,accel=kvm:tcg -m 384 -smp 2 \
    -kernel "$kernel" -initrd "$work/initrd.gz" -append 'console=ttyS0 quiet rdinit=/init panic=-1' \
    -nographic -monitor none -no-reboot -nic none < /dev/null > "$work/serial" 2>&1 ||
    ! grep -Fxq 'FURRBYTE_AWG_NETFILTER_PASS' <(tr -d '\r' < "$work/serial"); then
    tail -40 "$work/serial" >&2
    exit 1
fi
echo FURRBYTE_AWG_NETFILTER_PASS

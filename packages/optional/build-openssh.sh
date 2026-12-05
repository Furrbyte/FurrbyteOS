#!/usr/bin/env bash
set -euo pipefail

sources=$(realpath "${1:?Usage: build-openssh.sh SOURCE_DIR FRESH_STAGES_DIR}")
mkdir -p "${2:?Missing stages directory}"
out=$(realpath "$2")
client=$out/openssh-client
server=$out/openssh-server
mkdir "$client" "$server"
export LC_ALL=C SOURCE_DATE_EPOCH=1700000000
archive=openssh-10.6p2.tar.gz
(cd "$sources" && echo "9ae44872090cf2f06b3cf9ff147e7f16f309671340763ed2f99248398ae29d5b  $archive" | sha256sum -c -)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
tar --extract --file "$sources/$archive" --no-same-owner
cd openssh-10.6p2
./configure --prefix=/usr --sysconfdir=/etc/ssh --libexecdir=/usr/lib/openssh \
    --with-privsep-path=/run/sshd --with-pam --with-mantype=doc
make -j"${JOBS:-4}"
make DESTDIR="$client" install-nokeys
# Host-based client authentication is off by default. Package no setuid binaries.
chmod 0755 "$client/usr/lib/openssh/ssh-keysign"
for path in etc/ssh/{sshd_config,moduli} usr/sbin/sshd \
    usr/lib/openssh/{sshd-auth,sshd-session,sftp-server} \
    usr/share/man/man5/{sshd_config,moduli}.5 usr/share/man/man8/{sshd,sftp-server}.8; do
    install -d "$server/$(dirname "$path")"
    mv "$client/$path" "$server/$path"
done
rmdir "$client/run/sshd" "$client/run" "$client/usr/sbin"
for pkg in openssh-client openssh-server; do
    install -Dm644 LICENCE "$out/$pkg/usr/share/licenses/$pkg/LICENCE"
done

# These first values take precedence over later global defaults in sshd_config.
sed -i '1iPermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM yes' "$server/etc/ssh/sshd_config"
install -d "$server/etc/pam.d" "$server/usr/lib/systemd/"{system,system-preset}
cat > "$server/etc/pam.d/sshd" <<'EOF'
auth     include  system-auth
account  required pam_nologin.so
account  include  system-auth
password include  system-auth
session  include  system-auth
EOF
cat > "$server/usr/lib/openssh/prepare-sshd-user" <<'EOF'
#!/bin/sh
set -eu
if ! getent passwd sshd >/dev/null; then
    useradd --system --user-group --no-create-home --home-dir /run/sshd --shell /usr/sbin/nologin sshd
fi
# Refuse a pre-existing interactive or root-equivalent account for privilege separation.
getent passwd sshd | awk -F: '$3 != 0 && $4 != 0 && $6 == "/run/sshd" && $7 == "/usr/sbin/nologin" { ok=1 } END { exit !ok }'
EOF
chmod 0755 "$server/usr/lib/openssh/prepare-sshd-user"
echo 'disable sshd.service' > "$server/usr/lib/systemd/system-preset/50-openssh.preset"
cat > "$server/usr/lib/systemd/system/sshd.service" <<'EOF'
[Unit]
Description=OpenSSH server
After=network.target

[Service]
RuntimeDirectory=sshd
RuntimeDirectoryMode=0755
ExecStartPre=/usr/lib/openssh/prepare-sshd-user
ExecStartPre=/usr/bin/ssh-keygen -A
ExecStartPre=/usr/sbin/sshd -t
ExecStart=/usr/sbin/sshd -D -e
ExecReload=/usr/sbin/sshd -t
ExecReload=/usr/bin/kill -HUP $MAINPID
KillMode=process
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

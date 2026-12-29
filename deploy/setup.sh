#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
: "${PUBLIC_IP:?Set PUBLIC_IP to the server IPv4 address}"
BIND_IP="${BIND_IP:-$PUBLIC_IP}"
python3 -c 'import ipaddress,sys; [ipaddress.IPv4Address(x) for x in sys.argv[1:]]' "$PUBLIC_IP" "$BIND_IP"
umask 077
getent passwd ritm >/dev/null || useradd --system -U -d /var/lib/ritm -s /usr/sbin/nologin ritm
install -d -m 750 -g ritm /etc/ritm /opt/ritm
install -d -m 700 -o ritm -g ritm /var/lib/ritm
if ! test -s /etc/ritm/ritm.conf; then
 printf 'RITM_BIND=%s\nRITM_HOST=%s:8905\n' "$BIND_IP" "$PUBLIC_IP" > /etc/ritm/ritm.conf
 cat ritm.conf.example >> /etc/ritm/ritm.conf
fi
if ! test -s /etc/ritm/server.crt; then
 tmp=$(mktemp -d /run/ritm.XXXXXXXX)
 trap 'rm -f "$tmp/ca.key" "$tmp/req" "$tmp/ext"; rmdir "$tmp"' EXIT
 openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 600 -keyout "$tmp/ca.key" -out /etc/ritm/root.pem -subj '/CN=Pulse Local 8905' -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign'
 openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -keyout /etc/ritm/server.key -out "$tmp/req" -subj "/CN=$PUBLIC_IP"
 printf '%s\n' "subjectAltName=IP:$PUBLIC_IP" 'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature' 'extendedKeyUsage=serverAuth' > "$tmp/ext"
 openssl x509 -req -in "$tmp/req" -CA /etc/ritm/root.pem -CAkey "$tmp/ca.key" -set_serial 12345002 -days 180 -extfile "$tmp/ext" -out /etc/ritm/server.crt
 chgrp ritm /etc/ritm/server.*
 chmod 640 /etc/ritm/server.*
fi
if ! test -s /var/lib/ritm/access; then
 openssl rand -hex 20 > /var/lib/ritm/access
 chown ritm:ritm /var/lib/ritm/access
fi
install -m 640 -g ritm ../app/*.py ../app/*.html ../app/*.sql /opt/ritm/
install -m 644 ritm.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable ritm
systemctl restart ritm
sleep 1
systemctl is-active ritm

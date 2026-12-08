#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
trap 'echo "Setup failed at line $LINENO; inspect journalctl -u vector." >&2' ERR
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ $# -eq 1 ]] || { echo "Usage: $0 http://CLICKHOUSE_IP:8123" >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 ]] || { echo "Ubuntu 22.04 required." >&2; exit 1; }
command -v nginx >/dev/null || { echo "Install/configure Nginx first." >&2; exit 1; }
[[ $1 =~ ^https?://[A-Za-z0-9.-]+:[0-9]+$ ]] || { echo "Specify an HTTP(S) endpoint without a path." >&2; exit 1; }
export CLICKHOUSE_ENDPOINT=$1
read -rsp "Vector writer password (48 hex characters): " CLICKHOUSE_PASSWORD
echo
[[ $CLICKHOUSE_PASSWORD =~ ^[a-f0-9]{48}$ ]] || { echo "Invalid password format." >&2; exit 1; }
export CLICKHOUSE_PASSWORD

# Do not take over a pre-existing unrelated Vector deployment.
if command -v vector >/dev/null && [[ ! -f /etc/vector/clickhouse-nginx.env ]]; then
    echo "Existing unmanaged Vector installation detected. Merge vector/vector.yaml manually." >&2
    exit 1
fi
apt-get update
apt-get install -y ca-certificates curl jq
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if ! command -v vector >/dev/null; then
    curl -fsSL https://setup.vector.dev -o "$tmp/setup-vector.sh"
    bash "$tmp/setup-vector.sh"
    apt-get update
    apt-get install -y vector
    systemctl stop vector
fi
getent passwd vector >/dev/null
usermod -aG adm vector
install -d -o vector -g vector -m 0750 /var/lib/vector

# Install only the http-context format; do not modify existing S3 proxy blocks.
format=/etc/nginx/conf.d/00-s3-json-log.conf
if [[ -e "$format" ]]; then cp -a "$format" "$tmp/old-nginx"; fi
install -m 0644 "$ROOT/nginx/00-s3-json-log.conf" "$format"
if ! nginx -t; then
    if [[ -e "$tmp/old-nginx" ]]; then cp -a "$tmp/old-nginx" "$format"; else rm -f "$format"; fi
    exit 1
fi
systemctl reload nginx

# Validate configuration before replacing the service configuration.
install -o root -g vector -m 0640 "$ROOT/vector/vector.yaml" "$tmp/vector.yaml"
vector validate --no-environment "$tmp/vector.yaml"
install -o root -g vector -m 0640 "$tmp/vector.yaml" /etc/vector/clickhouse-nginx.yaml
printf 'CLICKHOUSE_ENDPOINT=%s\nCLICKHOUSE_PASSWORD=%s\n' "$CLICKHOUSE_ENDPOINT" "$CLICKHOUSE_PASSWORD" > "$tmp/vector.env"
install -m 0600 "$tmp/vector.env" /etc/vector/clickhouse-nginx.env

install -d /etc/systemd/system/vector.service.d
cat > /etc/systemd/system/vector.service.d/90-clickhouse-nginx.conf <<'UNIT'
[Service]
User=vector
Group=vector
SupplementaryGroups=adm
EnvironmentFile=/etc/vector/clickhouse-nginx.env
ExecStartPre=
ExecStartPre=/usr/bin/vector validate --no-environment /etc/vector/clickhouse-nginx.yaml
ExecStart=
ExecStart=/usr/bin/vector --config /etc/vector/clickhouse-nginx.yaml
UNIT
systemctl daemon-reload
systemctl enable vector
systemctl restart vector
systemctl is-active vector
echo "Add access_log /var/log/nginx/s3-access.log s3_json; to the existing S3 server block."
echo "Then run nginx -t && systemctl reload nginx."
echo "Check journalctl -u vector -f and the ClickHouse query in README."

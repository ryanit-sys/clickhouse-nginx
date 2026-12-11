#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
trap 'echo "Setup failed at line $LINENO; inspect journalctl -u vector." >&2' ERR
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ $# -ge 1 && $# -le 2 ]] || { echo "Usage: $0 http://CLICKHOUSE_IP:8123 [--geoip2]" >&2; exit 1; }
provider=fallback
if [[ $# -eq 2 ]]; then
    [[ $2 == --geoip2 ]] || { echo "Unknown option: $2" >&2; exit 1; }
    provider=geoip2
fi
NGINX_CONF_DIR=${NGINX_CONF_DIR:-/etc/nginx/conf.d}
NGINX_SERVICE=${NGINX_SERVICE:-nginx}
[[ -d "$NGINX_CONF_DIR" ]] || { echo "Set NGINX_CONF_DIR to an existing http-context include directory." >&2; exit 1; }
[[ "$provider" == fallback || -r /usr/share/GeoIP/GeoLite2-Country.mmdb ]] || { echo "Prepare GeoIP2 module and database first." >&2; exit 1; }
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
    curl -fsSL --proto '=https' --proto-redir '=https' https://install.datadoghq.com/vector/setup.sh -o "$tmp/setup-vector.sh"
    bash "$tmp/setup-vector.sh"
    apt-get update
    apt-get install -y vector
    systemctl stop vector
fi
getent passwd vector >/dev/null
usermod -aG adm vector
install -d -o vector -g vector -m 0750 /var/lib/vector

# Validate Vector before replacing any active configuration.
install -o root -g vector -m 0640 "$ROOT/vector/vector.yaml" "$tmp/vector.yaml"
vector validate --no-environment "$tmp/vector.yaml"

# Install exactly one country provider and the log format; preserve vhosts.
format="$NGINX_CONF_DIR/00-s3-json-log.conf"
country="$NGINX_CONF_DIR/00-s3-country.conf"
nginx -t
if [[ -e "$format" ]]; then cp -a "$format" "$tmp/old-nginx"; fi
if [[ -e "$country" ]]; then cp -a "$country" "$tmp/old-country"; fi
restore_nginx() {
    if [[ -e "$tmp/old-nginx" ]]; then cp -a "$tmp/old-nginx" "$format"; else rm -f "$format"; fi
    if [[ -e "$tmp/old-country" ]]; then cp -a "$tmp/old-country" "$country"; else rm -f "$country"; fi
}
if ! install -m 0644 "$ROOT/nginx/00-s3-country-$provider.conf" "$country" ||
   ! install -m 0644 "$ROOT/nginx/00-s3-json-log.conf" "$format" ||
   ! nginx -T > "$tmp/nginx-effective" 2>&1 ||
   ! grep -F "# configuration file $format:" "$tmp/nginx-effective" >/dev/null ||
   ! grep -F "# configuration file $country:" "$tmp/nginx-effective" >/dev/null ||
   ! systemctl reload "$NGINX_SERVICE"; then
    restore_nginx
    echo "Restored both Nginx files; check include paths, module and service." >&2
    exit 1
fi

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
echo "Then run nginx -t && systemctl reload $NGINX_SERVICE."
echo "Check journalctl -u vector -f and the ClickHouse query in README."

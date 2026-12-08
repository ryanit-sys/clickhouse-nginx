#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
trap 'echo "Installation failed at line $LINENO; inspect journalctl -u clickhouse-server." >&2' ERR

[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ $# -eq 3 ]] || { echo "Usage: $0 CLICKHOUSE_IP NGINX_IP GRAFANA_IP" >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
# Restrict this installer to a dedicated Ubuntu 22.04 host.
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 ]] || { echo "Ubuntu 22.04 required." >&2; exit 1; }
python3 - "$@" <<'PY'
import ipaddress, sys
for arg in sys.argv[1:]:
    ip = ipaddress.IPv4Address(arg)
    if ip.is_unspecified or ip.is_multicast:
        raise SystemExit("Unicast IPv4 addresses required")
PY
CH_IP=$1
NGINX_IP=$2
GRAFANA_IP=$3
ip -4 -o addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fx "$CH_IP" >/dev/null || { echo "ClickHouse IP is not assigned locally." >&2; exit 1; }
[[ -r "$ROOT/clickhouse/schema.sql" ]]

apt-get update
apt-get install -y ca-certificates curl gnupg openssl
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --fail --silent --show-error --location https://packages.clickhouse.com/rpm/lts/repodata/repomd.xml.key -o "$tmp/key"
gpg --batch --dearmor -o "$tmp/clickhouse.gpg" "$tmp/key"
install -m 0644 "$tmp/clickhouse.gpg" /usr/share/keyrings/clickhouse-keyring.gpg
printf 'deb [signed-by=/usr/share/keyrings/clickhouse-keyring.gpg arch=%s] https://packages.clickhouse.com/deb lts main\n' "$(dpkg --print-architecture)" > /etc/apt/sources.list.d/clickhouse.list
apt-get update

# Interactive first install: set a strong password for the local default user.
apt-get install -y clickhouse-server clickhouse-client

# Restrict the local administrator before exposing the service.
cat > "$tmp/local-admin.xml" <<'XML'
<clickhouse>
  <users>
    <default>
      <access_management>1</access_management>
      <networks replace="replace">
        <ip>127.0.0.1</ip>
        <ip>::1</ip>
      </networks>
    </default>
  </users>
</clickhouse>
XML
cat > "$tmp/nginx-logging.xml" <<XML
<clickhouse>
  <listen_host replace="replace">127.0.0.1</listen_host>
  <listen_host>$CH_IP</listen_host>
  <http_port>8123</http_port>
  <tcp_port>9000</tcp_port>
  <timezone>UTC</timezone>
</clickhouse>
XML
install -m 0644 "$tmp/local-admin.xml" /etc/clickhouse-server/users.d/90-nginx-local-admin.xml
install -m 0644 "$tmp/nginx-logging.xml" /etc/clickhouse-server/config.d/90-nginx-logging.xml
systemctl enable clickhouse-server
systemctl restart clickhouse-server

# Reuse locally stored random passwords on reruns. Never commit this file.
secret=/root/clickhouse-nginx.credentials
if [[ ! -e "$secret" ]]; then
    printf 'VECTOR_PASSWORD=%s\nGRAFANA_PASSWORD=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > "$secret"
fi
chmod 0600 "$secret"
VECTOR_PASSWORD=$(sed -n 's/^VECTOR_PASSWORD=//p' "$secret")
GRAFANA_PASSWORD=$(sed -n 's/^GRAFANA_PASSWORD=//p' "$secret")
[[ $VECTOR_PASSWORD =~ ^[a-f0-9]{48}$ && $GRAFANA_PASSWORD =~ ^[a-f0-9]{48}$ ]] || { echo "Invalid credentials file." >&2; exit 1; }

# SQL is supplied through a protected temporary file rather than command arguments.
cat "$ROOT/clickhouse/schema.sql" > "$tmp/setup.sql"
cat >> "$tmp/setup.sql" <<SQL
CREATE USER IF NOT EXISTS vector_writer IDENTIFIED WITH sha256_password BY '$VECTOR_PASSWORD' HOST IP '$NGINX_IP';
ALTER USER vector_writer IDENTIFIED WITH sha256_password BY '$VECTOR_PASSWORD' HOST IP '$NGINX_IP';
GRANT INSERT ON nginx_logs.access_logs TO vector_writer;

CREATE USER IF NOT EXISTS grafana_reader IDENTIFIED WITH sha256_password BY '$GRAFANA_PASSWORD' HOST IP '$GRAFANA_IP';
ALTER USER grafana_reader IDENTIFIED WITH sha256_password BY '$GRAFANA_PASSWORD' HOST IP '$GRAFANA_IP';
GRANT SELECT ON nginx_logs.access_logs TO grafana_reader;

CREATE SETTINGS PROFILE IF NOT EXISTS nginx_grafana_readonly SETTINGS readonly = 1, max_execution_time = 60 MAX 120 CHANGEABLE_IN_READONLY, max_memory_usage = 4000000000, max_threads = 4 TO grafana_reader;
ALTER SETTINGS PROFILE nginx_grafana_readonly SETTINGS readonly = 1, max_execution_time = 60 MAX 120 CHANGEABLE_IN_READONLY, max_memory_usage = 4000000000, max_threads = 4 TO grafana_reader;
SELECT version();
SHOW CREATE TABLE nginx_logs.access_logs;
SQL
echo "Enter the local ClickHouse default user password when prompted."
clickhouse-client --host 127.0.0.1 --user default --password --multiquery --queries-file "$tmp/setup.sql"

echo "Credentials (root only): $secret"
echo "Vector: http://$CH_IP:8123, user vector_writer"
echo "Grafana: $CH_IP:9000, Native protocol, user grafana_reader"
echo "Restrict ports 8123 and 9000 at the firewall. TLS is not configured."
ss -lntp | grep -E ':(8123|9000)\b'

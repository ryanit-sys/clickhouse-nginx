# Manual installation and validation

> [!NOTE]
> Follow the integrated configuration below. [Original Claude reference](docs/ClickHouse_Log_Nginx_S3_Gateway.md) is retained for provenance. See [OpenResty / GeoIP2](docs/GEOIP2.md) and [validation gates](docs/VALIDATION.md).

This branch is for step-by-step lab testing before running either repository installer. Run each block separately, inspect the result, and stop on failure. Do not run scripts/install-clickhouse.sh or scripts/configure-vector.sh during this procedure. The only vendor helper used below registers the Vector APT repository; review it before executing.

## 0. Lab topology and prerequisites

| Component | Example IPv4 | Ports |
| --- | --- | --- |
| ClickHouse (Ubuntu 22.04) | 10.10.10.10 | 8123 HTTP, 9000 Native |
| Existing Nginx + Vector (Ubuntu 22.04) | 10.10.10.11 | Existing S3 listener |
| Existing Grafana | 10.10.10.20 | Outbound TCP 9000 |

Replace all example addresses with actual addresses, including the actual source IP Grafana uses. Use a private network; HTTP and Native TCP are plaintext in this lab. Apply firewall restrictions before exposing ClickHouse. Do not disable the firewall or expose either port publicly. Use a fresh ClickHouse host; do not overwrite an unrelated Vector deployment or existing database.

On both servers:

~~~bash
sudo -i
apt update
apt install -y git curl ca-certificates gnupg openssl jq
git clone --branch manual-install --single-branch https://github.com/ryanit-sys/clickhouse-nginx.git /opt/clickhouse-nginx
cd /opt/clickhouse-nginx
hostname
ip -br addr
timedatectl status
~~~

Verify synchronized clocks and free disk space (df -h). Keep the repository's configuration files as the source of truth. No secrets should be committed.

## 1. ClickHouse server

### 1.1 Install packages

On ClickHouse only, configure the official LTS repository:

~~~bash
curl -fsSL https://packages.clickhouse.com/rpm/lts/repodata/repomd.xml.key -o /tmp/clickhouse-signing.key
gpg --show-keys --fingerprint /tmp/clickhouse-signing.key
gpg --dearmor < /tmp/clickhouse-signing.key > /usr/share/keyrings/clickhouse-keyring.gpg
chmod 0644 /usr/share/keyrings/clickhouse-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/clickhouse-keyring.gpg arch=$(dpkg --print-architecture)] https://packages.clickhouse.com/deb lts main" > /etc/apt/sources.list.d/clickhouse.list
apt update
apt-cache policy clickhouse-server clickhouse-client
apt install clickhouse-server clickhouse-client
systemctl enable --now clickhouse-server
systemctl status clickhouse-server --no-pager
clickhouse-client --host 127.0.0.1 --user default --password
~~~

Set a strong default-user password during package installation when prompted. Check the key fingerprint against the official repository information before trusting it.

In the SQL client:

~~~sql
SELECT version(), timezone();
SELECT 1;
EXIT;
~~~

Expected: successful local SQL connection, server active. Record the installed version.

### 1.2 Restrict the administrator and enable private network listeners

Review existing configuration first:

~~~bash
ls -l /etc/clickhouse-server/{config.d,users.d}
ss -lntp | grep -E ':(8123|9000)\b'
~~~

Create /etc/clickhouse-server/users.d/90-nginx-local-admin.xml:

~~~xml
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
~~~

Do not remove the package-generated default-user password configuration.

Create /etc/clickhouse-server/config.d/90-nginx-logging.xml (replace the private address):

~~~xml
<clickhouse>
    <listen_host replace="replace">127.0.0.1</listen_host>
    <listen_host>10.10.10.10</listen_host>
    <http_port>8123</http_port>
    <tcp_port>9000</tcp_port>
    <timezone>UTC</timezone>
</clickhouse>
~~~

If UFW is already enabled and inbound policy denies other access, add narrowly scoped allows (review existing broad allows and keep your SSH access):

~~~bash
ufw status verbose
ufw allow from 10.10.10.11 to 10.10.10.10 port 8123 proto tcp
ufw allow from 10.10.10.20 to 10.10.10.10 port 9000 proto tcp
~~~

Otherwise implement equivalent ACLs with the active firewall. Do not blindly enable UFW over an SSH session.

~~~bash
systemctl restart clickhouse-server
systemctl is-active clickhouse-server
ss -lntp | grep -E ':(8123|9000)\b'
curl -fsS http://127.0.0.1:8123/ping
~~~

Expected: active, listeners only on loopback and selected private address, ping returns Ok. If not, review journalctl -u clickhouse-server -n 100 --no-pager and /var/log/clickhouse-server/clickhouse-server.err.log.

### 1.3 Create the database and table

Inspect the SQL before executing:

~~~bash
cd /opt/clickhouse-nginx
cat clickhouse/schema.sql
clickhouse-client --host 127.0.0.1 --user default --password --multiquery --queries-file clickhouse/schema.sql
clickhouse-client --host 127.0.0.1 --user default --password
~~~

~~~sql
SHOW DATABASES;
SHOW CREATE TABLE nginx_logs.access_logs;
DESCRIBE TABLE nginx_logs.access_logs;
~~~

Expected: MergeTree, daily partitions, 90-day TTL, 25 columns (24 log fields plus ingest_time). The shared schema uses UTC millisecond timestamps.

### 1.4 Create service accounts manually

Generate two independent passwords in a protected terminal (openssl rand -hex 24, twice). Store them securely; replace the placeholders before executing. Avoid keeping SQL history with plaintext passwords: use a protected SQL file or start the client with CLICKHOUSE_HISTORY_FILE=/dev/null. Review server-side query logging and secure credentials according to your environment.

~~~sql
CREATE USER vector_writer
IDENTIFIED WITH sha256_password BY 'REPLACE_VECTOR_PASSWORD'
HOST IP '10.10.10.11';

GRANT INSERT ON nginx_logs.access_logs TO vector_writer;

CREATE USER grafana_reader
IDENTIFIED WITH sha256_password BY 'REPLACE_GRAFANA_PASSWORD'
HOST IP '10.10.10.20';

GRANT SELECT ON nginx_logs.access_logs TO grafana_reader;

CREATE SETTINGS PROFILE nginx_grafana_readonly
SETTINGS
    readonly = 1,
    max_execution_time = 60 MAX 120 CHANGEABLE_IN_READONLY,
    max_memory_usage = 4000000000,
    max_threads = 4
TO grafana_reader;

SHOW GRANTS FOR vector_writer;
SHOW GRANTS FOR grafana_reader;
EXIT;
~~~

These are first-install SQL statements, not a rerunnable migration. If a user already exists, inspect grants and use ALTER USER/ALTER SETTINGS PROFILE explicitly instead of blindly dropping it. If the same lab will later be managed by the automatic installer, reconcile the existing accounts, permissions and its credentials file first; the installer may rotate passwords and override configuration.

### 1.5 Test remote ingestion before installing Vector

On Nginx, curl will prompt for the writer password. Use an explicit synthetic row, so this test is independent of Nginx and Vector:

~~~bash
TEST_ID="manual-http-$(date +%s)"
printf '%s\n' "$TEST_ID"
printf '{"timestamp":"%s","node":"manual-test","host":"lab","client_ip":"127.0.0.1","request_id":"%s","method":"GET","uri":"/manual-http-test","status":200,"request_time":0.01}\n' "$(date -u '+%Y-%m-%d %H:%M:%S.%3N')" "$TEST_ID" |
curl --fail-with-body --show-error --user vector_writer \
  'http://10.10.10.10:8123/?query=INSERT%20INTO%20nginx_logs.access_logs%20FORMAT%20JSONEachRow&input_format_defaults_for_omitted_fields=1' \
  --data-binary @-
~~~

Expected: HTTP 200, usually an empty response. On ClickHouse as local admin:

~~~sql
SELECT timestamp, ingest_time, request_id, status, uri
FROM nginx_logs.access_logs
WHERE node = 'manual-test'
ORDER BY timestamp DESC LIMIT 5;
~~~

Negative test on Nginx: the writer must NOT be able to read the table (expect access denied, not HTTP 200):

~~~bash
curl --fail-with-body --user vector_writer \
  'http://10.10.10.10:8123/?query=SELECT%20count()%20FROM%20nginx_logs.access_logs'
~~~

If ingestion fails, resolve connectivity, authentication, schema or grants before proceeding. Synthetic test rows will expire normally via TTL.

## 2. Nginx JSON logging

### 2.1 Install only the format

Nginx and its S3 proxy must already be functional. Do not replace the virtual host or change the signed Host/URI. Back up the relevant vhost and any existing format file outside Nginx's included directories first.

~~~bash
cd /opt/clickhouse-nginx
nginx -v
nginx -t
cat nginx/00-s3-json-log.conf
install -m 0644 nginx/00-s3-country-fallback.conf /etc/nginx/conf.d/00-s3-country.conf
install -m 0644 nginx/00-s3-json-log.conf /etc/nginx/conf.d/00-s3-json-log.conf
nginx -t
~~~

Confirm /etc/nginx/conf.d/*.conf is included in the http context. OpenResty may use a different path and service. Use [GeoIP2 steps](docs/GEOIP2.md) to replace the fallback; never install both providers. For existing tables, back up and apply clickhouse/migrate-s3-fields.sql first. Review virtual-host bucket extraction and trusted proxies. The format includes the Nginx request ID, upstream S3 request ID, HTTP status, encoded path without query string, source IP, timings and sizes. Never log Authorization or presigned URL query parameters.

### 2.2 Enable logging for the existing S3 endpoint

Edit the actual S3 server block (or relevant location if logging is overridden). Add:

~~~nginx
access_log /var/log/nginx/s3-access.log s3_json;
~~~

If existing logs must be preserved, explicitly retain their access_log directives at the same level (Nginx inheritance matters). Optional request-ID headers in the existing proxy location:

~~~nginx
proxy_set_header X-Request-ID $request_id;
add_header X-Request-ID $request_id always;
~~~

Only add the optional headers after checking inheritance and existing proxy_set_header/add_header rules; forwarding a request ID is not required for collection. Configure Real IP only for explicitly trusted load balancers.

~~~bash
nginx -t && systemctl reload nginx
~~~

Generate a real request against your S3 endpoint, or a safe read-only request (an unauthenticated 403 is acceptable for this pipeline test):

~~~bash
curl -sS -D - -o /dev/null 'https://YOUR_S3_ENDPOINT/manual-log-test?test_marker=DO_NOT_LOG'
tail -n 1 /var/log/nginx/s3-access.log | jq .
tail -n 1 /var/log/nginx/s3-access.log | jq -e '.timestamp and .request_id and .status and (.uri | contains("?") | not)'
~~~

Replace YOUR_S3_ENDPOINT and use valid TLS; do not use a real secret as the test marker. Expected: valid JSON, request_id present, status matches the response, URI has no query string. If the log is empty, check vhost/location selection, file permissions and access_log inheritance. If buffered logging is enabled, allow the configured flush interval.

### 2.3 Check permissions and log rotation

~~~bash
stat /var/log/nginx/s3-access.log
cat /etc/logrotate.d/nginx
logrotate -d /etc/logrotate.d/nginx
~~~

Ubuntu usually rotates /var/log/nginx/*.log; verify rename/reopen, delaycompress and retention. Avoid overlapping rules or copytruncate. Ensure files remain readable by group adm after rotation. If Nginx initially created a different owner/group, correct it and the rotation policy rather than making logs world-readable.

## 3. Vector installation

### 3.1 Install from the official APT repository

On Nginx, check for existing Vector first (command -v vector; systemctl cat vector). If it already serves other pipelines, do not replace its service configuration; use a separate lab agent or plan a deliberate merge.

~~~bash
cd /opt/clickhouse-nginx
curl -fsSL --proto '=https' --proto-redir '=https' https://install.datadoghq.com/vector/setup.sh -o /tmp/vector-setup.sh
less /tmp/vector-setup.sh
bash /tmp/vector-setup.sh
apt update
apt-cache policy vector
apt install vector
systemctl stop vector
vector --version
~~~

The vendor setup helper only registers APT sources and signing keys. Vector's repository signing key changed on 2026-12-08; for an older existing APT setup follow the official migration guide (setup.sh --migrate). Never bypass signature verification.

### 3.2 Prepare permissions and configuration

~~~bash
getent passwd vector
usermod -aG adm vector
install -d -o vector -g vector -m 0750 /var/lib/vector
sudo -u vector test -r /var/log/nginx/s3-access.log && echo "Log readable"
cd /opt/clickhouse-nginx
cat vector/vector.yaml
install -o root -g vector -m 0640 vector/vector.yaml /etc/vector/clickhouse-nginx.yaml
install -m 0600 /dev/null /etc/vector/clickhouse-nginx.env
~~~

Edit /etc/vector/clickhouse-nginx.env with the actual values (never commit this file):

~~~ini
CLICKHOUSE_ENDPOINT=http://10.10.10.10:8123
CLICKHOUSE_PASSWORD=REPLACE_VECTOR_PASSWORD
~~~

The repository config reads the active log and first rotated log, parses JSON, converts the Nginx epoch-millisecond string to a timestamp, casts numeric values and batches to ClickHouse. The 10 GiB persistent disk buffer uses backpressure. Parse failures go to invalid-nginx-*.json. This is a finite buffer, not an exactly-once queue.

### 3.3 Validate configuration manually

In a protected root shell:

~~~bash
set -a
source /etc/vector/clickhouse-nginx.env
set +a
vector validate --no-environment /etc/vector/clickhouse-nginx.yaml
sudo --preserve-env=CLICKHOUSE_ENDPOINT,CLICKHOUSE_PASSWORD -u vector vector validate /etc/vector/clickhouse-nginx.yaml
unset CLICKHOUSE_ENDPOINT CLICKHOUSE_PASSWORD
~~~

Expected: both validations succeed (first checks syntax/topology, second checks runtime requirements and sink connectivity). If the second fails, inspect the precise error and confirm the writer HTTP insert test still passes; do not grant broad read/write access merely to pass a healthcheck. Validation should run while the service is stopped.

### 3.4 Configure systemd

Inspect the packaged service:

~~~bash
systemctl cat vector
mkdir -p /etc/systemd/system/vector.service.d
~~~

Create /etc/systemd/system/vector.service.d/90-clickhouse-nginx.conf:

~~~ini
[Service]
User=vector
Group=vector
SupplementaryGroups=adm
EnvironmentFile=/etc/vector/clickhouse-nginx.env
ExecStartPre=
ExecStartPre=/usr/bin/vector validate --no-environment /etc/vector/clickhouse-nginx.yaml
ExecStart=
ExecStart=/usr/bin/vector --config /etc/vector/clickhouse-nginx.yaml
~~~

~~~bash
systemctl daemon-reload
systemctl enable --now vector
systemctl status vector --no-pager
journalctl -u vector -n 100 --no-pager
~~~

Expected: active and no repeated authentication, parsing, schema or insert errors. Vector may start even when a sink healthcheck fails, so active alone is not proof of delivery.

## 4. End-to-end test and log correlation

On Nginx generate a unique, non-mutating request:

~~~bash
MARKER="manual-e2e-$(date +%s)"
curl -sS -D - -o /dev/null "https://YOUR_S3_ENDPOINT/$MARKER?test_marker=DO_NOT_LOG"
grep -F "$MARKER" /var/log/nginx/s3-access.log | tail -n 1 | jq .
grep -F "$MARKER" /var/log/nginx/s3-access.log | tail -n 1 | jq -r .request_id
~~~

Copy the request ID. Wait for the configured batch flush (5 seconds under normal low load); on ClickHouse:

~~~sql
SELECT timestamp, ingest_time, node, host, method, uri, status,
       request_time, upstream_addr, upstream_status,
       request_id, s3_request_id
FROM nginx_logs.access_logs
WHERE request_id = 'REPLACE_WITH_REQUEST_ID'
ORDER BY timestamp DESC;

SELECT node, count(), max(timestamp) AS last_event
FROM nginx_logs.access_logs GROUP BY node;

SELECT node,
       round(avg(dateDiff('millisecond', timestamp, toDateTime64(ingest_time, 3))), 0) AS avg_ingest_ms
FROM nginx_logs.access_logs
WHERE timestamp >= now() - INTERVAL 10 MINUTE AND node != 'manual-test'
GROUP BY node;
~~~

Expected: matching request ID, status, URI, node and timings; ingest_time populated. Ingest time has second precision, so small negative measured delays are possible due to rounding; larger differences suggest clock skew or conversion errors. An S3 request ID can be empty or "-" if the backend did not return that header. Compare against the raw Nginx line, not just counts.

## 5. Grafana

Install the official ClickHouse data source plugin on the existing Grafana host:

~~~bash
grafana cli plugins install grafana-clickhouse-datasource
systemctl restart grafana-server
~~~

For containerized Grafana, use the plugin installation procedure appropriate to its deployment. Configure Connections > Data sources > Add ClickHouse:

| Setting | Value |
| --- | --- |
| Name | ClickHouse-Nginx |
| Server | 10.10.10.10 |
| Port | 9000 |
| Protocol | Native |
| User | grafana_reader |
| Password | Generated Grafana password |
| Default database | nginx_logs |
| Default table | access_logs (if exposed by plugin) |
| Secure | Off only for this isolated lab |

Save & test. In Grafana Explore, use SQL mode:

~~~sql
SELECT 1 SETTINGS max_execution_time = 30;
~~~

Then query actual rows:

~~~sql
SELECT timestamp, request_id, host, method, uri, status
FROM nginx_logs.access_logs
WHERE timestamp >= now() - INTERVAL 1 HOUR
ORDER BY timestamp DESC LIMIT 100;
~~~

Import grafana/nginx-s3-dashboard.json from this branch. Choose the ClickHouse data source and set the time range to the last hour. Confirm the 17 panels render, including cache status/ratio and top bucket/country/key ID/object path. Select S3 Gateway (node) and Domain (host) from the two dynamic dropdowns. Confirm both support multi-select and All, and verify that every panel follows the selections. Options are refreshed for the selected dashboard time range. Use the Request trace table's column filters for displayed rows or query exact request IDs in Explore (the trace table is limited to 1000 rows). Compare the matching row with the raw Nginx record. Repeat for S3 request ID if present. Use Query Inspector if a macro or variable fails with the installed plugin. Record plugin version.

To test the read-only account without attempting destructive operations, run in Explore:

~~~sql
INSERT INTO nginx_logs.access_logs SELECT * FROM nginx_logs.access_logs WHERE 0;
~~~

Expected: rejected by readonly or lack of INSERT permission; the SELECT condition inserts no rows even if permissions were accidentally broader. If it succeeds, inspect grants and settings immediately.

This is request-ID correlation, not OpenTelemetry distributed tracing.

## 6. Failure and recovery tests (isolated lab only)

Do not interrupt a live shared logging system. Use test requests against a safe endpoint, record the generated request IDs before each test, and compare after recovery.

### 6.1 ClickHouse outage

1. Confirm Vector is healthy and record the initial disk usage (du -sh /var/lib/vector).
2. Stop ClickHouse using systemctl stop clickhouse-server.
3. Send several safe GET requests with unique markers to Nginx. Record their request IDs from the access log.
4. Inspect journalctl -u vector -n 100 --no-pager and du -sh /var/lib/vector. Expect retries/buffering; small batches may not visibly increase rounded disk usage.
5. Start ClickHouse using systemctl start clickhouse-server.
6. Verify all recorded IDs eventually appear. Investigate duplicates and missing rows.

~~~sql
SELECT request_id, count() AS copies
FROM nginx_logs.access_logs
WHERE request_id IN ('REPLACE_ID_1', 'REPLACE_ID_2')
GROUP BY request_id;
~~~

Expected: each recorded ID present; ideally one row each. Delivery is at-least-once under supported conditions, not exactly-once.

### 6.2 Vector restart and checkpoint

Stop Vector, generate a new test request, restart Vector and confirm its request ID arrives. Then restart again and check that previously acknowledged logs are not unnecessarily replayed. Do not delete /var/lib/vector; it contains file checkpoints and disk buffer state.

### 6.3 Nginx log rotation

Inspect logrotate -d /etc/logrotate.d/nginx first. In a disposable lab only, force rotation with logrotate -f /etc/logrotate.d/nginx (this rotates all logs covered by that rule). Send safe requests before and after rotation. Verify both IDs, new file permissions and Vector journal. If rotation is shared with production, test during scheduled rotation instead. The bundled file source follows the active file and .1 only, so long outages across several rotations can lose logs.

### 6.4 Invalid event handling

Use a disposable lab log or isolated Vector test configuration. Do not append invalid records to an active production access log. Feed an invalid JSON line and verify the dropped-event sink creates an invalid-nginx-*.json file under /var/lib/vector. Verify valid events continue to arrive. Establish separate retention/monitoring for these files.

### 6.5 Storage and retention

~~~sql
SHOW CREATE TABLE nginx_logs.access_logs;

SELECT count() AS active_parts, sum(rows) AS rows,
       formatReadableSize(sum(bytes_on_disk)) AS disk_usage
FROM system.parts
WHERE active AND database = 'nginx_logs' AND table = 'access_logs';

SELECT toDate(timestamp) AS day, count() AS requests
FROM nginx_logs.access_logs GROUP BY day ORDER BY day DESC;
~~~

Expected: TTL 90 days, reasonable part counts, sufficient disk for merges and buffer. TTL deletion is asynchronous; do not shorten production retention or force destructive operations just to test it. For an accelerated TTL test, use a separate disposable table.

## 7. Troubleshooting matrix

| Symptom | Inspect first |
| --- | --- |
| ClickHouse not listening | systemctl status, journal, XML conflicts, IP assignment |
| HTTP 401/403 or access denied | credentials, source IP, SHOW GRANTS |
| Nginx no JSON output | nginx -T locally, vhost/location inheritance, log path |
| Vector permission denied | namei -l, stat, adm membership, service restart |
| Vector schema/parse error | raw JSON, VRL transform, invalid event files, ClickHouse schema |
| Vector active but no rows | sink healthcheck, HTTP insert test, journal, batch flush, checkpoints |
| Grafana readonly setting error | settings profile and max_execution_time constraint |
| Grafana empty panel | time range, filters, actual rows, Query Inspector |
| Missing logs during outage | buffer capacity, source retention, rotation, disk space |

## 8. Acceptance checklist

Record results in TESTING.md. All applicable checks should pass before adopting scripts. Never store passwords, private production log data or actual customer object paths in the public repository.

## 9. Rollback

Stop Vector and disable its service if needed; preserve /var/lib/vector and invalid logs for investigation. Remove only the lab-specific systemd drop-in after saving a backup, reload systemd, and restore the previous service config if any. Restore the prior S3 vhost from its backup (remove the new access_log first), then remove the added log-format file and country provider, run nginx -t and reload. Avoid removing the Nginx format while the vhost still references it.

For ClickHouse, back up config and data first; remove only the added lab XML files if reverting listeners/admin access, then restart and verify local access. Revert only the firewall rules added for the lab. Do not purge packages, drop tables, or delete data directories as a routine rollback. Do not remove credentials needed for recovery.

## References

- https://packages.clickhouse.com/
- https://vector.dev/docs/setup/installation/package-managers/apt/
- https://vector.dev/releases/0.62.0/
- https://vector.dev/docs/administration/validating/
- https://vector.dev/docs/reference/configuration/sinks/clickhouse/
- https://vector.dev/docs/reference/configuration/sources/file/
- https://nginx.org/en/docs/http/ngx_http_log_module.html
- https://grafana.com/docs/plugins/grafana-clickhouse-datasource/latest/configure/

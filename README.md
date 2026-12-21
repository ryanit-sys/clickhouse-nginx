# ClickHouse Nginx Logging

## S3 request test tool — Ubuntu 24.04

Cache testing: set `cache_requests` in JSON or answer the interactive cache GET count. The tool reads a new object repeatedly and reports actual cache headers, including HIT, MISS, BYPASS and UNKNOWN. It attempts versioning only on its temporary test bucket. Request success and confirmation of cache HIT/MISS are reported separately.

Use `bash run.sh --config users.json --save` to test multiple users sequentially from a JSON file. Copy `tools/s3-request-test/users.example.json` for the configuration format. In insecure mode, one notice is printed and repeated urllib3 certificate warnings are suppressed only during the run.

See [the quick-start guide](tools/s3-request-test/README.md) or download [v0.4.0](downloads/s3-request-test-0.4.0.tar.gz). Enter URL, Access key, Private key (S3 Secret key), and error request count. HTTPS endpoints include an interactive certificate-verification choice; press Enter to keep verification enabled. The tool selects test cases and displays a result table; use `bash run.sh --save` for CSV, JSONL and JSON files. No ClickHouse connection or UID input is required. Real backend 500 errors cannot be forced by the normal S3 workload.

Centralized Nginx S3 access logging on Ubuntu 22.04 LTS using one ClickHouse server and one existing Nginx server. Vector runs on Nginx; an existing Grafana instance is used for visualization.

```mermaid
flowchart LR
  C[S3 Client] --> N[Nginx / S3 Gateway]
  N --> S[S3 Backend]
  N --> L[JSON access log]
  L --> V[Vector / disk buffer]
  V -->|HTTP 8123| CH[(ClickHouse)]
  G[Grafana] -->|Native TCP 9000| CH
```

## Repository layout

| Path | Purpose |
| --- | --- |
| `scripts/install-clickhouse.sh` | Install ClickHouse LTS and initialize schema/users |
| `clickhouse/schema.sql` | MergeTree schema, indexes, 90-day TTL |
| `scripts/configure-vector.sh` | Install/configure Vector and the Nginx log format |
| `nginx/00-s3-json-log.conf` | JSON format with millisecond timestamps |
| `nginx/s3-vhost.example.conf` | Directives to add to an existing S3 virtual host |
| `vector/vector.yaml` | File collection, VRL parsing, ClickHouse sink and disk buffer |
| `grafana/nginx-s3-dashboard.json` | Importable Grafana dashboard, 17 panels, 2 filters (S3 Gateway and Domain) |

## 1. Prerequisites

- Two dedicated Ubuntu 22.04 hosts, with root access, synchronized clocks, and a private network. Nginx and the S3 proxy must already work.
- Existing Grafana with the official ClickHouse plugin v4 or compatible newer release.
- Example IPs: ClickHouse `10.10.10.10`, Nginx `10.10.10.11`, Grafana `10.10.10.20` (Grafana can be on an existing host; use its actual source IP).
- Before installation, restrict inbound TCP 8123 to Nginx, TCP 9000 to Grafana; deny other remote access at the firewall. The scripts do not alter firewall policies or enable TLS.
- These are dedicated-host installers, not migration scripts for an existing production ClickHouse or Vector installation. Review upstream package scripts before execution.

## 2. ClickHouse server

```bash
git clone https://github.com/ryanit-sys/clickhouse-nginx.git
cd clickhouse-nginx
sudo bash scripts/install-clickhouse.sh 10.10.10.10 10.10.10.11 10.10.10.20
```

Set a strong local `default` user password if prompted during package installation. Enter it again when the client initializes SQL. The script installs from the LTS repository, restricts the local admin to loopback, and creates an INSERT-only writer and SELECT-only Grafana reader restricted by source IP. It generates separate random 48-character hex passwords.

Read credentials privately on ClickHouse: `sudo cat /root/clickhouse-nginx.credentials`. Transfer only the relevant password using a secure channel; do not paste credentials into GitHub or logs. On reruns the same credentials are reused. The schema creates the table if absent and adds five columns idempotently. For existing deployments back up and run clickhouse-client --password --multiquery --queries-file clickhouse/migrate-s3-fields.sql before updating the agent; do not rerun the full installer against unrelated existing deployments. Retention remains 90 days; no table rename/drop.

## 3. Nginx server

```bash
git clone https://github.com/ryanit-sys/clickhouse-nginx.git
cd clickhouse-nginx
sudo bash scripts/configure-vector.sh http://10.10.10.10:8123
```

Enter `VECTOR_PASSWORD` from the ClickHouse credentials file. The script installs the JSON format and Vector, sets log read permissions, validates configuration and enables the service. It intentionally does not rewrite the existing S3 virtual host.

Default country is XX. For GeoIP2, follow [docs/GEOIP2.md](docs/GEOIP2.md), then use configure-vector.sh with --geoip2 as second argument. For OpenResty set NGINX_CONF_DIR and NGINX_SERVICE via sudo env after verifying actual paths/unit. The installer validates both active files and restores them on failure. Review virtual-host bucket map and trusted Real IP proxies.

Add the following directive inside your existing S3 `server` block (or the relevant `location` if it overrides logging):

```nginx
access_log /var/log/nginx/s3-access.log s3_json;
```

Optional correlation headers (review existing header inheritance first): `proxy_set_header X-Request-ID $request_id;` and `add_header X-Request-ID $request_id always;`. Do not change the signed Host or URI used by the S3 backend. Nginx generates its own request ID and logs the upstream `x-amz-request-id` when present. For a trusted reverse proxy, configure `set_real_ip_from` and `real_ip_header` explicitly; do not trust arbitrary client headers.

```bash
sudo nginx -t && sudo systemctl reload nginx
sudo tail -f /var/log/nginx/s3-access.log | jq .
sudo journalctl -u vector -f
sudo -u vector test -r /var/log/nginx/s3-access.log
sudo logrotate -d /etc/logrotate.d/nginx
```

Ubuntu's standard Nginx logrotate typically covers `/var/log/nginx/*.log`, using rename/reopen and delaycompress. Verify the actual rules, file owner/group (`adm`), retention and rotation behavior. Do not create overlapping logrotate rules or use copytruncate. Vector reads the active log and first rotated file; prolonged outages beyond local retention can lose data.

## 4. Verify ingestion

Generate a request through the actual S3 endpoint, then on ClickHouse:

```bash
clickhouse-client --password
```
```sql
SELECT timestamp, node, host, method, uri, status, request_id, s3_request_id
FROM nginx_logs.access_logs ORDER BY timestamp DESC LIMIT 10;

SELECT node, count(), max(timestamp) AS last_log
FROM nginx_logs.access_logs GROUP BY node;

SELECT formatReadableSize(sum(bytes_on_disk)) AS disk_usage, sum(rows) AS rows
FROM system.parts WHERE active AND database = 'nginx_logs';
```

## 5. Grafana

Install the official `grafana-clickhouse-datasource` plugin (e.g. `grafana cli plugins install grafana-clickhouse-datasource`, then restart Grafana; use the appropriate installation method for your deployment). Add a ClickHouse data source: host `10.10.10.10`, port `9000`, Native protocol, username `grafana_reader`, its generated password, database `nginx_logs`. Save & test.

Import `grafana/nginx-s3-dashboard.json` via Dashboards > New > Import and choose the ClickHouse data source. The dashboard includes requests, errors, latency percentiles, response bytes, top IPs/paths, upstream errors and a request trace table. Use S3 Gateway (node) and Domain (host) dynamic dropdowns with multi-select and All. Additional panels include HIT/(HIT+MISS), cache status/body bytes, top buckets, countries, key IDs and paths. Use trace/Explore for exact request IDs. Other cache states are excluded from HIT ratio; UNKNOWN includes old/uncached rows.

## 6. Troubleshooting and operational limits

- If no data arrives, check `nginx -T`, file ownership, `journalctl -u vector`, connectivity to TCP 8123 and ClickHouse user source-IP restrictions. Vector healthcheck errors may indicate connectivity or authentication problems.
- Test an outage in a lab: stop ClickHouse, generate requests, verify Vector buffering, restart ClickHouse and check request IDs arrive. Check duplicate IDs, log rotation and agent restarts. Delivery is not exactly-once.
- A 10 GiB disk buffer with backpressure reduces loss but is finite. Monitor disk usage, rejected inserts, invalid events and ingestion delay. Invalid event files under `/var/lib/vector/invalid-nginx-*.json` require monitoring and retention. No automatic cleanup is included.
- Logs exclude full Authorization, query strings and signatures. Access-key IDs, forwarded-for, object paths, IPs and user agents are sensitive; restrict access. Key ID is not authenticated identity. Review retention, access control and separate existing error/access logs. HTTP/native connections are unencrypted; configure verified TLS (8443/9440) before use on untrusted networks.
- Default retention is 90 days (TTL deletion is asynchronous); measure actual bytes per day and leave headroom for merges. Single-node ClickHouse is a single point of failure; arrange backups and restore tests.
- Request tracing means ID correlation across logs, not OpenTelemetry distributed spans. Dashboard SQL assumes the bundled schema; use Grafana's trusted users and restrict data source access.
- This baseline is not end-to-end validated against your hosts. Package versions are not pinned; validate in a lab before production.

## Branches, GeoIP2 and validation

- main: script-based install. Run `bash tests/validate.sh` first. See [validation status and lab gates](docs/VALIDATION.md).
- [manual-install](https://github.com/ryanit-sys/clickhouse-nginx/tree/manual-install): separate manual installation, no merge required.
- `scripts/build-openresty-geoip2.sh`: optional source build, no binary install or restart; `scripts/prepare-geoip2.sh`: update MMDB after supplying local MaxMind credentials. See [GeoIP2 manual](docs/GEOIP2.md).
- [Claude source](docs/ClickHouse_Log_Nginx_S3_Gateway.md) retained for provenance only. Its alternative table/retention is not the integrated schema.

## References

- https://packages.clickhouse.com/
- https://vector.dev/docs/setup/installation/package-managers/apt/
- https://vector.dev/docs/reference/configuration/sinks/clickhouse/
- https://vector.dev/docs/reference/configuration/sources/file/
- https://nginx.org/en/docs/http/ngx_http_log_module.html
- https://grafana.com/docs/plugins/grafana-clickhouse-datasource/latest/

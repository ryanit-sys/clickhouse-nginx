# ClickHouse Nginx Logging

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
| `grafana/nginx-s3-dashboard.json` | Importable Grafana dashboard, 11 panels, 2 query variables (S3 Gateway and Domain) |

## Manual installation branch

This branch documents a manual, checkpoint-based lab deployment. Do not run the repository's automated installers during the initial test.

1. Read [MANUAL_INSTALL.md](MANUAL_INSTALL.md) and execute each block on the indicated host.
2. Use [TESTING.md](TESTING.md) to record pass/fail results and deviations.
3. After acceptance, compare the working configuration with the scripts on [main](https://github.com/ryanit-sys/clickhouse-nginx/tree/main). Test automation on fresh VMs.

The schema, Nginx format, Vector configuration and installer scripts are retained unchanged for comparison. The dashboard has two dynamic dropdowns (S3 Gateway = node, Domain = host), with multi-select and All. Request details remain in the Request trace table. The manual guide uses the updated official Vector APT repository bootstrap following the signing-key change on 2026-12-08.

## Imported OpenResty / GeoIP2 S3 Gateway guide

[ClickHouse_Log_Nginx_S3_Gateway.md](docs/ClickHouse_Log_Nginx_S3_Gateway.md) is the Vietnamese deployment reference imported from Claude on 2026-12-11. It is a reconstructed configuration, not a verified export from a running server.

It documents OpenResty compilation with `ngx_http_geoip2_module` (including `libmaxminddb-dev`), GeoLite2 Country database updates, S3 bucket and access-key extraction, cache HIT/MISS statistics, log rotation, Vector disk buffering and ClickHouse operations.

**Keep the two pipelines separate until lab validation.** The imported guide is not a drop-in replacement for the baseline configuration or Grafana dashboard.

| Item | Repository baseline | Imported reference |
| --- | --- | --- |
| Database/table | `nginx_logs.access_logs` | `logs.nginx_s3` |
| Time | `timestamp` (DateTime64(3), UTC) | `time` (DateTime, UTC) |
| Client address | `client_ip` | `remote_addr` |
| Response body size | `body_bytes_sent` | `bytes_sent` (also body only) |
| Gateway identity | `node` | Not defined |
| JSON log path | `/var/log/nginx/s3-access.log` | `/var/log/nginx/s3_access.json` |
| Retention | 90 days | 30 days |
| Vector disk buffer | 10 GiB | 1 GiB |
| Additional fields | Request correlation / upstream timing | Country, bucket, cache status, access-key ID and forwarded-for |

### Integration checkpoints

- Verify the actual OpenResty binary, installation prefix, configuration paths, PID file, service unit and original configure flags before rebuilding. The guide's default paths are examples.
- If adapting the baseline, preserve `node`, millisecond timestamps and request correlation fields; extend the SQL schema, JSON format and VRL transform together. Validate both Grafana dropdowns (S3 Gateway and Domain) and existing panels.
- Test country lookup behind trusted proxies, path-style/virtual-host-style bucket extraction, cache statuses, log rotation and Vector outage recovery. Do not log presigned URL query strings, credentials or MaxMind license keys; restrict access-key IDs and client IP data.
- Do not rename the existing table or change retention without a backup, migration plan and explicit decision. Keep the existing APT installation guidance and secret handling unless separately validated.
- Use [TESTING.md](TESTING.md) for lab acceptance. Automated installers and the current dashboard are unchanged.

## Quick start

~~~bash
git clone --branch manual-install --single-branch https://github.com/ryanit-sys/clickhouse-nginx.git
cd clickhouse-nginx
~~~

Follow the manual guide. No installation command is executed by cloning.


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

## Quick start

~~~bash
git clone --branch manual-install --single-branch https://github.com/ryanit-sys/clickhouse-nginx.git
cd clickhouse-nginx
~~~

Follow the manual guide. No installation command is executed by cloning.


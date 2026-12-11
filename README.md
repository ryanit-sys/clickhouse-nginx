# ClickHouse Nginx S3 Logging — Manual installation

Independent manual-install branch for step-by-step testing on Ubuntu 22.04. No repository installers are required. The shared configuration and dashboard match main.

## Start here

1. [MANUAL_INSTALL.md](MANUAL_INSTALL.md): ClickHouse, Nginx, Vector and Grafana.
2. [docs/GEOIP2.md](docs/GEOIP2.md): optional OpenResty build and GeoLite2 database.
3. [TESTING.md](TESTING.md): manual acceptance checklist.
4. [docs/VALIDATION.md](docs/VALIDATION.md): test status and remaining gates.

    git clone --branch manual-install --single-branch https://github.com/ryanit-sys/clickhouse-nginx.git

## Integrated design

S3 client → Nginx/OpenResty → backend; JSON log → Vector (10 GiB disk buffer) → ClickHouse HTTP 8123; Grafana uses Native TCP 9000. Keep ports private.

- nginx_logs.access_logs: 25 columns, millisecond UTC timestamps, node/host, request IDs, 90-day TTL. Five added fields: country_code, bucket, upstream_cache_status, access_key, proxy_add_x_forwarded_for.
- Existing data: back up, run clickhouse/migrate-s3-fields.sql before updating agent. No rename/drop. Keep old fields and retention.
- Install exactly one country provider as 00-s3-country.conf. Default XX; GeoIP2 optional. Configure virtual-host bucket map for actual domain.
- Grafana: 17 panels and only S3 Gateway and Domain filters; new cache and top bucket/country/key ID/object path panels.
- Never log complete Authorization, presigned query or signatures. Key IDs and IPs need access controls; IDs are not verified identity.

## Source and automation

[Original Claude document](docs/ClickHouse_Log_Nginx_S3_Gateway.md) is preserved, but uses an alternate table/retention. The separate [main branch](https://github.com/ryanit-sys/clickhouse-nginx/tree/main) contains the script-based installation. Test on fresh VMs. Scripts in manual-install are for comparison only, not part of the manual procedure.

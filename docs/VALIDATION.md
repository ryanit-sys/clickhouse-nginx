# Validation and release gates

Run bash tests/validate.sh from repository root. It runs Bash syntax checks, the schema/log/VRL/dashboard contract and (if installed) Vector configuration validation without external services.

Editing-session evidence: nginx 1.26.3 fallback configuration passed nginx -t and five real localhost requests (anonymous, SigV4 header, SigV2 header, SigV4 presigned query, SigV2 query). All 24 fields, expected ID/bucket/encoded path/XX, no signature marker. Schema/log/VRL/dashboard structure was checked; actual ClickHouse SQL execution, Vector and Grafana were not available in this environment. No production deployment was performed.

## Required lab gates (both branches)

1. On fresh Ubuntu 22.04, install ClickHouse; rerun schema.sql twice. Test migration on a copy of an existing table: row counts unchanged, 25 columns, retention 90 days. Back up before migration.
2. Validate Vector and actual ingestion, including old-format replay, new fields, exact request IDs, ingest_time and least-privilege grants. Verify valid and invalid event handling.
3. On an OpenResty replica, build/install module with original flags, licensed MMDB, verify public-IP country and trusted Real IP; fallback returns XX. Check database update schedule.
4. Test path-style and configured virtual-host buckets; cacheable GET requests for HIT/MISS; verify no full query or signature logged.
5. Import dashboard; verify all 17 panels, S3 Gateway and Domain dropdowns, multi-select/All, time range, SQL/trace and real cache data.
6. Verify outage recovery, rotation, checkpoints, duplicates, disk headroom, permissions, rollback; record package versions and sanitized evidence.

Static validation is not end-to-end acceptance. Test automated installers on fresh VMs, not the already configured manual lab.

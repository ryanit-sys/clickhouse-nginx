#!/usr/bin/env python3
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
def read(p):
    return (root / p).read_text()

schema = read("clickhouse/schema.sql")
log = read("nginx/00-s3-json-log.conf")
vector = read("vector/vector.yaml")
migration = read("clickhouse/migrate-s3-fields.sql")
dashboard = json.loads(read("grafana/nginx-s3-dashboard.json"))
fields = re.findall(r"""'"([a-z0-9_]+)":\"""", log)
assert len(fields) == len(set(fields)) == 24, fields
assert all(re.search(r"\b" + field + r"\s+(DateTime|LowCardinality|String|UInt|Float)", schema) for field in fields)
for field in ("country_code", "bucket", "upstream_cache_status", "access_key", "proxy_add_x_forwarded_for"):
    assert f"ADD COLUMN IF NOT EXISTS {field}" in migration
    assert f".{field} =" in vector
assert migration.strip() in schema
assert not re.search(r"\b(DROP|TRUNCATE|RENAME)\s+TABLE\b", migration, re.I)
assert 'INTERVAL 90 DAY' in schema and '10737418240' in vector
assert '"uri":"$request_uri"' not in log and '"authorization"' not in log
assert [v["name"] for v in dashboard["templating"]["list"]] == ["s3_gateway", "domain"]
panels = dashboard["panels"]
assert len(panels) == len({p["id"] for p in panels}) == 17
for panel in panels:
    sql = panel["targets"][0]["rawSql"]
    assert "nginx_logs.access_logs" in sql and "$__timeFilter_ms(timestamp)" in sql
    assert "$s3_gateway" in sql and "$domain" in sql
print("PASS: log/schema/VRL/dashboard contract")

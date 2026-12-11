-- Apply before deploying the new log format; safe to rerun.
ALTER TABLE nginx_logs.access_logs
    ADD COLUMN IF NOT EXISTS country_code LowCardinality(String) DEFAULT 'XX',
    ADD COLUMN IF NOT EXISTS bucket LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS upstream_cache_status LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS access_key String DEFAULT '',
    ADD COLUMN IF NOT EXISTS proxy_add_x_forwarded_for String DEFAULT '';

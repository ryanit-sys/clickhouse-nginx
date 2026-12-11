CREATE DATABASE IF NOT EXISTS nginx_logs;

CREATE TABLE IF NOT EXISTS nginx_logs.access_logs
(
    timestamp DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    ingest_time DateTime DEFAULT now(),
    node LowCardinality(String),
    host LowCardinality(String),
    client_ip String,
    request_id String,
    s3_request_id String,
    method LowCardinality(String),
    uri String CODEC(ZSTD(3)),
    protocol LowCardinality(String),
    status UInt16,
    request_length UInt64,
    body_bytes_sent UInt64,
    request_time Float64,
    upstream_addr String,
    upstream_status String,
    upstream_connect_time String,
    upstream_header_time String,
    upstream_response_time String,
    user_agent String CODEC(ZSTD(3)),
    INDEX idx_request_id request_id TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_s3_request_id s3_request_id TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_client_ip client_ip TYPE bloom_filter(0.01) GRANULARITY 4
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (toStartOfHour(timestamp), host, timestamp)
TTL toDateTime(timestamp) + INTERVAL 90 DAY DELETE
SETTINGS index_granularity = 8192;

-- Apply before deploying the new log format; safe to rerun.
ALTER TABLE nginx_logs.access_logs
    ADD COLUMN IF NOT EXISTS country_code LowCardinality(String) DEFAULT 'XX',
    ADD COLUMN IF NOT EXISTS bucket LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS upstream_cache_status LowCardinality(String) DEFAULT '',
    ADD COLUMN IF NOT EXISTS access_key String DEFAULT '',
    ADD COLUMN IF NOT EXISTS proxy_add_x_forwarded_for String DEFAULT '';

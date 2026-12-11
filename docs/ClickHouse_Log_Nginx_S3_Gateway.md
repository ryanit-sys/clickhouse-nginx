# Triển khai ClickHouse lưu log Nginx S3 Gateway

> [!IMPORTANT]
> Cấu hình trong tài liệu được **dựng lại theo yêu cầu đã trao đổi**, không phải bản copy từ server. Đối chiếu tên cột, IP, đường dẫn với hệ thống thật trước khi áp dụng.
> Giả định: **Ubuntu 22.04/24.04**, ClickHouse single node, retention 30 ngày. Grafana đã có sẵn nên không đề cập cài đặt.

## 1. Tổng quan

```
Client ─► OpenResty (S3 Gateway + GeoIP2) ─► S3 backend
                │ JSON access log
                ▼
             Vector ──HTTP :8123──► ClickHouse (logs.nginx_s3) ◄── Grafana (có sẵn)
```

| Thành phần | Chạy trên | Vai trò |
|---|---|---|
| OpenResty (link `nginx`) + `ngx_http_geoip2_module` | Gateway | Proxy/cache S3, gắn mã quốc gia, ghi log JSON |
| `geoipupdate` + GeoLite2-Country | Gateway | Database IP → quốc gia |
| Vector | Gateway | Đọc log, đẩy vào ClickHouse |
| ClickHouse | Log server | Lưu trữ, truy vấn |

## 2. So sánh ngắn

| Tiêu chí | ClickHouse | Elasticsearch / OpenSearch | Grafana Loki | VictoriaLogs |
|---|---|---|---|---|
| Kiểu lưu trữ | Cột (columnar) | Inverted index | Chỉ index label, nén chunk | Cột, tự index token |
| Truy vấn | SQL | Query DSL / ES\|QL / PPL | LogQL | LogsQL |
| Thống kê, Top N | Rất mạnh | Khá | Yếu khi cardinality cao (IP, URL) | Khá |
| Full-text search | Có (cần thiết kế index) | Rất mạnh | Quét brute-force | Tốt |
| Dung lượng đĩa | Thấp | Cao | Thấp | Thấp |
| RAM | Trung bình | Cao | Thấp – trung bình | Thấp |
| Vận hành | Phải tự thiết kế schema | Quản lý shard, heap JVM | Đơn giản, chú ý label | Đơn giản nhất |

**Lý do chọn ClickHouse:** log S3 Gateway có cấu trúc cố định, nhu cầu chính là thống kê (bytes, HIT/MISS, Top 10 IP/URL, quốc gia).

## 3. Chuẩn bị

- [ ] Log server: SSD, đồng bộ NTP, tắt swap
- [ ] Gateway và log server cùng timezone chuẩn (khuyến nghị lưu UTC)
- [ ] Tài khoản MaxMind (Account ID + License Key)
- [ ] Mở port `8123` từ Gateway và Grafana đến ClickHouse; `9000` nếu Grafana dùng native protocol

## 4. Cài ClickHouse (log server)

### 4.1 Cài đặt

```bash
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg
curl -fsSL 'https://packages.clickhouse.com/rpm/lts/repodata/repomd.xml.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/clickhouse-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/clickhouse-keyring.gpg arch=$(dpkg --print-architecture)] https://packages.clickhouse.com/deb stable main" \
  | sudo tee /etc/apt/sources.list.d/clickhouse.list
sudo apt-get update
sudo apt-get install -y clickhouse-server clickhouse-client   # đặt password cho user default khi được hỏi
sudo systemctl enable --now clickhouse-server
```

### 4.2 Cho phép kết nối từ xa

`/etc/clickhouse-server/config.d/listen.xml`

```xml
<clickhouse>
    <listen_host>10.0.0.10</listen_host>   <!-- IP nội bộ của log server -->
    <listen_host>127.0.0.1</listen_host>
</clickhouse>
```

```bash
sudo systemctl restart clickhouse-server
```

> [!CAUTION]
> **Không expose `8123`/`9000` ra Internet.** Chỉ listen IP nội bộ và giới hạn bằng firewall.

### 4.3 Database, bảng, user

Tên cột **trùng 100% key JSON** trong `log_format s3json` (mục 5.4). `clickhouse-client --password`

```sql
CREATE DATABASE IF NOT EXISTS logs;

CREATE TABLE IF NOT EXISTS logs.nginx_s3
(
    time                      DateTime('UTC') CODEC(Delta, ZSTD(1)),
    remote_addr               String,
    proxy_add_x_forwarded_for String CODEC(ZSTD(3)),
    host                      LowCardinality(String),
    country_code              LowCardinality(String),
    method                    LowCardinality(String),
    uri                       String CODEC(ZSTD(3)),
    bucket                    LowCardinality(String),
    upstream_cache_status     LowCardinality(String),
    access_key                String,
    status                    UInt16,
    bytes_sent                UInt64,
    request_length            UInt64,
    request_time              Float32,
    upstream_addr             String,
    upstream_status           LowCardinality(String),
    upstream_response_time    String,
    user_agent                String CODEC(ZSTD(3)),
    request_id                String
)
ENGINE = MergeTree
PARTITION BY toDate(time)
ORDER BY (host, bucket, time)
TTL time + INTERVAL 30 DAY
SETTINGS ttl_only_drop_parts = 1;

CREATE USER IF NOT EXISTS vector_writer IDENTIFIED BY 'ĐỔI_MẬT_KHẨU_1';
GRANT INSERT, SELECT ON logs.nginx_s3 TO vector_writer;

CREATE USER IF NOT EXISTS grafana_reader IDENTIFIED BY 'ĐỔI_MẬT_KHẨU_2';
GRANT SELECT ON logs.* TO grafana_reader;
```

> [!WARNING]
> **Bảng `logs.nginx_s3` đã tồn tại** thì `CREATE TABLE IF NOT EXISTS` sẽ bỏ qua, không thêm cột. Dừng Vector, đổi tên bảng cũ rồi chạy lại khối SQL trên:
> ```sql
> RENAME TABLE logs.nginx_s3 TO logs.nginx_s3_old;
> ```
> Dashboard Grafana đang dùng tên cột cũ phải sửa query theo tên mới.

> [!NOTE]
> - `upstream_status`, `upstream_response_time` để **String** vì có thể rỗng (cache HIT) hoặc nhiều giá trị (`502, 200`) khi retry upstream.
> - `bytes_sent` đang lấy từ `$body_bytes_sent` (**chỉ body**, không gồm header).

## 5. OpenResty + GeoIP2 (Gateway)

OpenResty **đã cài và link vào `nginx`**, chỉ cần configure lại kèm module GeoIP2.

### 5.1 Kiểm tra hiện trạng, backup

```bash
ls -l $(which nginx)      # phải trỏ về /usr/local/openresty/nginx/sbin/nginx
nginx -V                  # ghi lại version và các tùy chọn --with-*
sudo cp -a /usr/local/openresty /usr/local/openresty.bak-$(date +%F)
```

### 5.2 Configure với module GeoIP2

```bash
sudo apt-get install -y build-essential git libmaxminddb0 libmaxminddb-dev mmdb-bin \
  libpcre2-dev libpcre3-dev libssl-dev zlib1g-dev

OR_VER=$(nginx -v 2>&1 | grep -oP 'openresty/\K[0-9.]+')   # đúng version đang chạy
cd /usr/local/src
sudo wget https://openresty.org/download/openresty-${OR_VER}.tar.gz
sudo tar xzf openresty-${OR_VER}.tar.gz
sudo git clone https://github.com/leev/ngx_http_geoip2_module.git

cd openresty-${OR_VER}
sudo ./configure -j$(nproc) \
  --prefix=/usr/local/openresty \
  --with-pcre-jit \
  --with-http_ssl_module \
  --with-http_v2_module \
  --with-http_realip_module \
  --with-http_stub_status_module \
  --add-module=/usr/local/src/ngx_http_geoip2_module
sudo make -j$(nproc)
sudo make install

nginx -V 2>&1 | grep -o ngx_http_geoip2_module     # xác nhận đã có module
nginx -t
```

> [!WARNING]
> - **Giữ đủ các `--with-*` đang có** trong `nginx -V`, thiếu là mất tính năng.
> - **Không copy nguyên** output `nginx -V` vào `./configure`: các dòng `--add-module=../...` và `--prefix=.../nginx` do OpenResty tự sinh.
> - `make install` **ghi đè binary**: làm trong khung giờ bảo trì, **restart** (không reload) sau khi cấu hình xong.
> - Module build tĩnh (`--add-module`) nên **không cần `load_module`**.
> - Rollback: trả lại thư mục `.bak` rồi restart.

### 5.3 GeoLite2 database

```bash
sudo add-apt-repository -y ppa:maxmind/ppa
sudo apt-get update && sudo apt-get install -y geoipupdate
```

`/etc/GeoIP.conf`

```
AccountID YOUR_ACCOUNT_ID
LicenseKey YOUR_LICENSE_KEY
EditionIDs GeoLite2-Country
DatabaseDirectory /usr/share/GeoIP
```

```bash
sudo chmod 600 /etc/GeoIP.conf
sudo geoipupdate -v
mmdblookup --file /usr/share/GeoIP/GeoLite2-Country.mmdb --ip 8.8.8.8 country iso_code
echo '17 3 * * 3,6 root /usr/bin/geoipupdate' | sudo tee /etc/cron.d/geoipupdate
```

> [!CAUTION]
> **Không commit License Key** lên Git hay dán vào ticket/chat.

### 5.4 Cấu hình log

`/usr/local/openresty/nginx/conf/nginx.conf`

```nginx
http {
    geoip2 /usr/share/GeoIP/GeoLite2-Country.mmdb {
        auto_reload 60m;
        $geoip2_country_code default=XX source=$remote_addr country iso_code;
    }

    # --- Biến tự định nghĩa (path-style: /<bucket>/<object>) ---
    map $uri $s3_bucket_path {
        default                      "";
        "~^/(?<s3_bkt>[^/]+)"        $s3_bkt;
    }

    # Access key từ header (SigV4 / SigV2)
    map $http_authorization $s3_key_header {
        default                             "";
        "~Credential=(?<s3_k4>[^/,]+)/"     $s3_k4;
        "~^AWS (?<s3_k2>[^:]+):"            $s3_k2;
    }
    # Access key từ presigned URL
    map $args $s3_key_query {
        default                                              "";
        "~*(^|&)X-Amz-Credential=(?<s3_kq>[^&%/]+)"          $s3_kq;
    }
    map $s3_key_header $s3_access_key {
        ""       $s3_key_query;
        default  $s3_key_header;
    }

    log_format s3json escape=json
      '{"time":"$time_iso8601","remote_addr":"$remote_addr","proxy_add_x_forwarded_for":"$proxy_add_x_forwarded_for","host":"$host","country_code":"$geoip2_country_code",'
      '"method":"$request_method","uri":"$uri","bucket":"$s3_bucket_path","upstream_cache_status":"$upstream_cache_status",'
      '"access_key":"$s3_access_key","status":$status,"bytes_sent":$body_bytes_sent,'
      '"request_length":$request_length,"request_time":$request_time,'
      '"upstream_addr":"$upstream_addr","upstream_status":"$upstream_status",'
      '"upstream_response_time":"$upstream_response_time",'
      '"user_agent":"$http_user_agent","request_id":"$request_id"}';

    access_log /var/log/nginx/s3_access.json s3json;

    # ... server / location S3 gateway hiện tại ...
}
```

```bash
sudo mkdir -p /var/log/nginx
sudo nginx -t && sudo systemctl restart nginx     # đổi tên service nếu unit là openresty
```

> [!IMPORTANT]
> - `$s3_bucket_path` và `$s3_access_key` **không phải biến có sẵn**. Nếu config hiện tại đã định nghĩa thì **giữ của bạn, bỏ các `map` ở trên**.
> - Bucket kiểu virtual-host (`<bucket>.domain`) thì lấy từ `$host` thay vì `$uri`.
> - `$geoip2_country_code` phải viết **liền một dòng**, không để bị ngắt khi copy/paste.
> - `$uri` là URI **sau rewrite**: nếu location có `rewrite`, kiểm tra giá trị log và bucket.

> [!CAUTION]
> - **Presigned URL chứa `X-Amz-Signature` trong query string.** Log dùng `$uri` (không có query string), không đổi sang `$request_uri`.
> - `access_key` không phải secret key nhưng vẫn là **thông tin nhạy cảm**: giới hạn quyền đọc log.
> - `proxy_add_x_forwarded_for` chứa header do client gửi, **có thể giả mạo**.
> - **Đứng sau LB/CDN/HAProxy** thì phải cấu hình `real_ip`, nếu không IP và quốc gia đều sai:
>   ```nginx
>   set_real_ip_from 10.0.0.0/24;     # chỉ IP proxy tin cậy
>   real_ip_header X-Forwarded-For;
>   real_ip_recursive on;
>   ```

`/etc/logrotate.d/nginx-s3`

```
/var/log/nginx/s3_access.json {
    daily
    rotate 7
    compress
    delaycompress
    missingok
    notifempty
    create 0640 www-data adm
    sharedscripts
    postrotate
        [ -f /usr/local/openresty/nginx/logs/nginx.pid ] && kill -USR1 $(cat /usr/local/openresty/nginx/logs/nginx.pid)
    endscript
}
```

> [!NOTE]
> Đổi `www-data` theo user trong directive `user` của `nginx.conf`.

## 6. Vector (Gateway)

### 6.1 Vector là gì

Service mã nguồn mở viết bằng **Rust**, làm pipeline cho log/metrics/traces: **sources** (đọc) → **transforms** (parse, lọc bằng ngôn ngữ VRL) → **sinks** (đẩy đi). Ở đây: file log → parse JSON → ClickHouse. Vai trò tương tự Logstash, Fluent Bit.

| Mốc | Sự kiện |
|---|---|
| 2019 | Timber.io phát hành Vector dạng open source, mục tiêu tránh vendor lock-in |
| 02/2021 | Datadog mua lại Timber |
| Hiện tại | Datadog duy trì, giấy phép MPL-2.0; là lõi của Datadog Observability Pipelines |

Chạy được dạng **agent** (trên từng node, như tài liệu này) hoặc **aggregator** (gom tập trung).

### 6.2 Cài đặt

```bash
bash -c "$(curl -L https://setup.vector.dev)"
sudo apt-get install -y vector
sudo usermod -aG adm vector
```

`/etc/vector/vector.yaml` (thay toàn bộ file mẫu)

```yaml
data_dir: /var/lib/vector

sources:
  nginx_s3_file:
    type: file
    include:
      - /var/log/nginx/s3_access.json
    read_from: end

transforms:
  nginx_s3_parse:
    type: remap
    inputs: [nginx_s3_file]
    source: |
      . = parse_json!(string!(.message))

sinks:
  clickhouse:
    type: clickhouse
    inputs: [nginx_s3_parse]
    endpoint: http://10.0.0.10:8123
    database: logs
    table: nginx_s3
    auth:
      strategy: basic
      user: vector_writer
      password: "ĐỔI_MẬT_KHẨU_1"
    compression: gzip
    date_time_best_effort: true
    skip_unknown_fields: false
    batch:
      timeout_secs: 5
    buffer:
      type: disk
      max_size: 1073741824   # 1 GiB
      when_full: block
```

```bash
sudo chown root:vector /etc/vector/vector.yaml && sudo chmod 640 /etc/vector/vector.yaml
sudo -u vector vector validate /etc/vector/vector.yaml
sudo systemctl enable --now vector
journalctl -u vector -f
```

> [!WARNING]
> - **Tên field trong log JSON phải khớp tên cột** ClickHouse. Đổi một bên thì đổi cả hai.
> - Giữ `batch`. Insert từng dòng nhỏ gây lỗi `Too many parts`.

## 7. Kiểm tra

- [ ] Gửi request thử: `curl -I http://<gateway>/<object>` (2 lần để thấy MISS → HIT)
- [ ] Log đã ghi: `tail -n1 /var/log/nginx/s3_access.json | python3 -m json.tool`
- [ ] Dữ liệu đã vào ClickHouse:

```sql
SELECT * FROM logs.nginx_s3 ORDER BY time DESC LIMIT 5;

-- Cache HIT / MISS / tổng
SELECT
    countIf(upstream_cache_status = 'HIT')  AS hit,
    countIf(upstream_cache_status = 'MISS') AS miss,
    count()                                 AS total,
    formatReadableSize(sumIf(bytes_sent, upstream_cache_status = 'HIT'))  AS hit_bytes,
    formatReadableSize(sumIf(bytes_sent, upstream_cache_status = 'MISS')) AS miss_bytes,
    formatReadableSize(sum(bytes_sent)) AS total_bytes
FROM logs.nginx_s3
WHERE time >= now() - INTERVAL 1 DAY;

-- Top 10 client IP (đổi remote_addr thành uri, bucket, access_key để xem Top khác)
SELECT remote_addr, count() AS requests, formatReadableSize(sum(bytes_sent)) AS bytes
FROM logs.nginx_s3
WHERE time >= now() - INTERVAL 1 DAY
GROUP BY remote_addr ORDER BY requests DESC LIMIT 10;

-- Theo quốc gia
SELECT country_code, count() AS requests
FROM logs.nginx_s3
WHERE time >= now() - INTERVAL 1 DAY
GROUP BY country_code ORDER BY requests DESC;
```

> [!NOTE]
> `total` có thể **lớn hơn** `hit + miss` vì còn `EXPIRED`, `BYPASS`, `STALE`, `UPDATING`, `REVALIDATED` hoặc rỗng (request không qua cache).

## 8. Vận hành

- [ ] Theo dõi dung lượng:

```sql
SELECT database, table, formatReadableSize(sum(bytes_on_disk)) AS size, sum(rows) AS rows
FROM system.parts WHERE active
GROUP BY database, table ORDER BY sum(bytes_on_disk) DESC;
```

- [ ] Đổi retention: `ALTER TABLE logs.nginx_s3 MODIFY TTL time + INTERVAL 90 DAY;`
- [ ] Kiểm tra `geoipupdate` chạy định kỳ
- [ ] Backup `/etc/clickhouse-server/`, `/etc/vector/`, config OpenResty

> [!WARNING]
> - Các bảng `system.*_log` **tự phình to** theo thời gian, cần đặt TTL nếu đĩa nhỏ.
> - IP client và User-Agent là dữ liệu cá nhân: đặt retention và phân quyền phù hợp.

## 9. Lỗi thường gặp

| Triệu chứng | Kiểm tra |
|---|---|
| Không có dữ liệu | `journalctl -u vector`; quyền đọc file log; firewall `8123`. `read_from: end` chỉ lấy dòng mới |
| `Authentication failed` | User/password trong `vector.yaml` |
| `Unknown field` | Field log không khớp cột |
| `country_code` = `XX` | IP private, thiếu `real_ip`, hoặc database lỗi |
| `unknown directive "geoip2"` | Binary chưa có module: kiểm tra `nginx -V`, symlink |
| `unknown "s3_access_key" variable` | Thiếu `map` định nghĩa biến (mục 5.4) |
| `Too many parts` | Tăng batch ở Vector |

## Tham khảo

- [ClickHouse trên Debian/Ubuntu](https://clickhouse.com/docs/get-started/setup/self-managed/debian-ubuntu.md)
- [Vector APT](https://vector.dev/docs/setup/installation/package-managers/apt/)
- [Vector tại Datadog Open Source](https://opensource.datadoghq.com/projects/vector/)
- [Datadog mua lại Timber](https://vector.dev/blog/datadog-acquisition/)
- [ngx_http_geoip2_module](https://github.com/leev/ngx_http_geoip2_module)

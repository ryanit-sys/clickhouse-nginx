# Kiểm thử request S3 và thống kê UID

## Tải và chạy nhanh trên Ubuntu 24.04

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv curl
curl -fL https://raw.githubusercontent.com/ryanit-sys/clickhouse-nginx/main/downloads/s3-request-test-0.1.0.tar.gz -o s3-request-test-0.1.0.tar.gz
curl -fL https://raw.githubusercontent.com/ryanit-sys/clickhouse-nginx/main/downloads/s3-request-test-0.1.0.tar.gz.sha256 -o s3-request-test-0.1.0.tar.gz.sha256
sha256sum -c s3-request-test-0.1.0.tar.gz.sha256
tar -xzf s3-request-test-0.1.0.tar.gz
cd s3-request-test-0.1.0
bash install.sh
bash run.sh
```

Chạy bằng tài khoản thường. Installer chỉ tạo `.venv` trong thư mục công cụ; kết quả nằm trong `results/`. Số request nhập vào bao gồm mọi case đo, không phải số request cho mỗi case. Không cần quyền quản trị Ceph trên máy chạy tool; tạo user/bucket riêng trước theo bước 1.

Audit nhanh: `bash run.sh audit results/run-TIMESTAMP-PID.jsonl events.jsonl`.

**Tương thích schema:** audit cần `s3.events` với các cột site, cluster, gateway, eid, rid, user_id, status. Schema logging cũ ở thư mục gốc repository không tương đương; công cụ không tự migrate database.

Công cụ chạy trên máy có Python và kết nối tới gateway S3. Đối chiếu với schema `s3.events` trong bộ triển khai hiện có. Chưa xác nhận hệ thống đang chạy: cần thực thi với URL và tài khoản thực tế.

## 1. Tạo hai user trên máy quản trị Ceph

Chạy từng lệnh, lưu access/secret key vào nơi quản lý bí mật. Không đưa output vào log chia sẻ. Nếu UID đã tồn tại, chọn UID mới; không sửa user đang dùng.

```bash
radosgw-admin user create --uid=s3-acceptance-a --display-name='S3 acceptance A'
radosgw-admin user create --uid=s3-acceptance-b --display-name='S3 acceptance B'
```

Dùng credentials A tạo một bucket riêng bằng công cụ S3 đang dùng. Giữ bucket private, không cấp B quyền truy cập. A cần quyền đọc, ghi, liệt kê bucket để kiểm thử missing object trả 404. Nhập UID chính xác, bao gồm tenant nếu có. Không dùng bucket chứa dữ liệu thật.

## 2. Chuẩn bị máy chạy

Trong thư mục bộ công cụ, tạo môi trường Python rồi cài SDK. Trên Windows thay `python3` bằng `python`, dùng `.venv\Scripts\python.exe` thay `.venv/bin/python`.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install boto3
.venv/bin/python test_s3.py interactive run.jsonl
```

Nhập endpoint, site, cluster, gateway đúng như log Vector; bucket, số request và hai bộ credentials. Key được nhập ẩn và chỉ giữ trong bộ nhớ. TLS được kiểm tra mặc định; với CA riêng cấu hình `AWS_CA_BUNDLE`. Không tắt xác minh TLS.

Số request là số thao tác SDK được đo, chạy tuần tự, không retry SDK; redirect nội bộ nếu endpoint sai có thể tạo thêm HTTP request. Dùng đúng endpoint/region. Sáu trường hợp lặp vòng: PUT 200, GET 200, Range 206, object thiếu 404, user B bị từ chối 403, Range ngoài object 416. File kết quả ghi từng request, status và request ID. File đã tồn tại sẽ không bị ghi đè. Object nằm dưới prefix ngẫu nhiên `s3-acceptance/`; giữ lại để kiểm tra, sau đó chỉ xóa prefix của lần chạy đó.

## 3. Mở rộng mã 400 và 500 trong lab

Không phải mọi số nguyên từ 200 đến 500 đều là response hợp lệ của S3. Bộ mặc định kiểm tra các mã thông dụng ở trên. Muốn kiểm tra 400/500, dùng manifest với thao tác và fixture lab đã được chuẩn bị để RGW trả đúng mã đó. Không tự gây lỗi dịch vụ sản xuất. Nếu chưa có fixture thì hai mã này **chưa được kiểm thử**.

Chế độ manifest dùng AWS profile đã cấu hình trên máy, không ghi secret trong JSON. Ví dụ dưới chỉ dùng khi quản trị viên đã chuẩn bị object/đường dẫn gây lỗi 500 ở lab:

```json
{
  "endpoint": "https://s3-lab.example.com",
  "site": "lab", "cluster": "ceph-lab", "gateway": "gw-lab",
  "cases": [{
    "name": "controlled-rgw-500", "profile": "s3-test-a",
    "operation": "get_object",
    "params": {"Bucket": "test-private", "Key": "controlled-error"},
    "status": 500, "uid": "s3-acceptance-a"
  }]
}
```

```bash
.venv/bin/python test_s3.py run cases.json run-500.jsonl
```

500 do gateway sinh trước RGW có thể không có request ID/UID; không thể đối chiếu bằng công cụ này và không được coi là PASS. Muốn bao phủ trường hợp này cần thêm edge request ID vào response và manifest. Không gán UID theo access key hay bucket owner. Với lỗi xác thực, UID có thể là `unknown`; chỉ kỳ vọng UID khi có bằng chứng RGW đã xác thực.

## 4. Xuất log và đối chiếu

Trên ClickHouse, chờ ít nhất 60 giây sau request cuối và chờ pipeline nạp đủ log. Thay khoảng UTC bằng thời gian chạy, mở rộng hai đầu để tránh lệch đồng hồ. Xuất từ một nguồn `s3.events` chuẩn, không ghép các replica thành nhiều bản sao.

```bash
clickhouse-client --query "SELECT site,cluster,gateway,eid,rid,user_id,status FROM s3.events WHERE ts >= toDateTime('2026-12-21 00:00:00','UTC') AND ts < toDateTime('2026-12-22 00:00:00','UTC') FORMAT JSONEachRow" > events.jsonl
```

Chuyển file về máy chạy và đối chiếu:

```bash
.venv/bin/python test_s3.py audit run.jsonl events.jsonl > audit.json
```

Exit code 0 chỉ khi mọi request có status mong muốn, đúng một event khớp site/cluster/gateway/request ID, đúng status và UID. Thiếu request ID, thiếu log, trùng log hoặc sai UID đều không PASS. Kiểm tra lại sau reconciliation nếu log đến muộn; không đổi UID kỳ vọng chỉ để đạt PASS. Cache có thể tái dùng request ID: kết quả trùng phải được điều tra, không tự khử trùng.

Đây là đối chiếu từng request trong `s3.events`, chưa xác nhận snapshot 5 phút hoặc dashboard Grafana. Để nghiệm thu đầy đủ, cần thêm lần chạy với B được cấp đọc object do A sở hữu (GET phải ghi UID B), hai site, cache HIT/MISS, anonymous, log đến muộn và snapshot trước/sau reconciliation. Chạy grant quyền trong bucket test theo quy trình quản trị hiện hành, sau đó dùng manifest với profile B và UID B. Tổng request phải giữ nguyên sau reconciliation.

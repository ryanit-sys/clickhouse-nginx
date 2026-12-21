# S3 Request Test v0.4.0 — Ubuntu 24.04

Nhập URL, Access key, Private key (S3 Secret key), số request lỗi. Với HTTPS, tool hỏi thêm lựa chọn bỏ xác minh certificate ngay sau URL. Tool tự chọn trường hợp kiểm thử, chạy tuần tự và hiển thị bảng. Không cần ClickHouse, site, cluster, gateway, UID hoặc tên bucket. Các câu hỏi và thông báo trong script dùng tiếng Anh.

## 1. Tải và cài

Chạy trên Ubuntu 24.04 có kết nối đến endpoint S3. Cài công cụ bằng tài khoản thường; chỉ bước apt cần sudo.

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv curl
BASE=https://raw.githubusercontent.com/ryanit-sys/clickhouse-nginx/main/downloads
curl -fLO "$BASE/s3-request-test-0.4.0.tar.gz"
curl -fLO "$BASE/s3-request-test-0.4.0.tar.gz.sha256"
sha256sum -c s3-request-test-0.4.0.tar.gz.sha256
tar -xzf s3-request-test-0.4.0.tar.gz
cd s3-request-test-0.4.0
bash install.sh
```

Installer tạo `.venv` ngay trong thư mục và chạy kiểm thử logic bằng SDK stub. Không sửa dịch vụ S3 hoặc cài package Python vào hệ thống.

## 2. Chạy, xem bảng

Mặc định chỉ hiển thị trên terminal, không lưu kết quả ra file.

```bash
bash run.sh
```

Nhập URL dạng `https://s3.example.com` (có thể thêm port), không kèm bucket, đường dẫn hoặc query. Access key và Private key được nhập ẩn; Private key ở đây là **S3 Secret access key**, không phải SSH private key. Số request lỗi và số cache GET là số nguyên không âm; tổng phải lớn hơn 0. Đặt số request lỗi bằng 0 để chỉ chạy cache.

Tool tự thực hiện:

1. Gọi ListBuckets để phát hiện quyền truy cập và canonical owner ID nếu được phép.
2. Thử tạo bucket mới `s3-check-<UUID>` và một object nhỏ. Không đổi policy/ACL và không ghi vào bucket có sẵn.
3. Nếu tạo được fixture, luân phiên GET object không tồn tại (404, hoặc 403 nếu thiếu quyền), Range ngoài object (416), điều kiện If-Match không khớp (412).
4. Nếu không tạo được fixture, chỉ GET tên object ngẫu nhiên không tồn tại. Chọn một bucket được liệt kê nếu có, nếu không dùng tên bucket ngẫu nhiên. Response dự kiến 403/404. Không yêu cầu bạn nhập thêm.
5. Xóa object và bucket do chính lần chạy tạo thành công; không xóa nội dung hoặc bucket có sẵn. Nếu cleanup thất bại, bảng hiển thị tên bucket để bạn kiểm tra.

Ví dụ bảng minh họa khi yêu cầu 6 request lỗi:

```text
Phase    | Case                | HTTP | Count | Expected
---------+---------------------+------+-------+---------
setup    | discover            | 200  | 1     | YES
setup    | create-test-bucket  | 200  | 1     | YES
setup    | put-probe           | 200  | 1     | YES
workload | missing-object      | 404  | 2     | YES
workload | invalid-range       | 416  | 2     | YES
workload | precondition-failed | 412  | 2     | YES
cleanup  | delete-probe        | 204  | 1     | YES
cleanup  | delete-test-bucket  | 204  | 1     | YES
```

Phần cuối hiển thị số request lỗi yêu cầu, số đã gửi, số HTTP 4xx/5xx thực nhận, tổng thao tác gồm setup/cleanup và trạng thái dọn dẹp. Request chuẩn bị/dọn dẹp được thống kê riêng: nhập 100 không có nghĩa toàn bộ lần chạy chỉ có 100 HTTP request. SDK redirect có thể tạo thêm HTTP request; log đếm thao tác SDK. Tool tắt retry thông thường, chạy tuần tự tối đa khoảng 10 request lỗi/giây.

Nếu response bất ngờ trả 200, tool ghi đúng 200 và báo chưa đạt số lỗi; không tự gửi thêm vô hạn. Lỗi kết nối không tính là lỗi HTTP và dừng workload. Sai key được phát hiện ở bước đầu sẽ dừng. Có thể Ctrl+C trong workload để dừng và thử cleanup.

## 3. Tùy chọn lưu file

Thêm `--save` để lưu cả ba định dạng vào `results/`:

```bash
bash run.sh --save
```

Hoặc chỉ định tên file JSONL; CSV và summary JSON dùng cùng tên gốc. Đường dẫn tương đối tính từ thư mục tool.

```bash
bash run.sh --save results/site-a.jsonl
```

- `site-a.csv`: bảng tổng hợp theo phase/case/HTTP, mở bằng Excel hoặc LibreOffice.
- `site-a.jsonl`: từng thao tác, thời gian UTC, status, RGW request ID và edge request ID nếu response có; dùng để tự đối chiếu log.
- `site-a.summary.json`: tổng số request, bucket, run ID, canonical owner ID nếu đọc được, tình trạng cleanup.

Không lưu credentials; không ghi đè file kết quả đã tồn tại. Trên Ubuntu, file kết quả chỉ tài khoản chạy có quyền truy cập mặc định.

## 4. Cert tự ký và báo lỗi chi tiết

Chỉ cần `bash run.sh`. Ngay sau URL HTTPS, tool hỏi bằng tiếng Anh:

```text
URL: https://s3.example.com
Skip TLS certificate verification? [y/N]: y
Access key:
Private key (S3 Secret key):
Number of error requests: 200
```

Nhập `y` để bỏ xác minh certificate cho lần chạy đó; `n` hoặc Enter để giữ xác minh. Nhập sai lựa chọn sẽ hỏi lại. URL HTTP không có câu hỏi certificate. Lựa chọn không lưu qua lần chạy sau.

Các tham số cũ vẫn hoạt động; nếu truyền `--insecure` hoặc `--ca-bundle`, tool không hỏi lại:

```bash
bash run.sh --insecure
# Kèm lưu kết quả
bash run.sh --insecure --save
```

`--insecure` bỏ kiểm tra CA/hostname/hạn certificate; kết nối HTTPS vẫn được mã hóa nhưng không xác minh danh tính server. Tool ghi rõ chế độ này trên terminal và trong summary. Mặc định vẫn xác minh certificate, không tự chuyển sang insecure khi gặp lỗi.

Nếu có file CA, có thể giữ xác minh TLS bằng:

```bash
bash run.sh --ca-bundle /path/to/lab-ca.pem --save
```

Không dùng đồng thời `--insecure` và `--ca-bundle`. Có thể tiếp tục dùng biến `AWS_CA_BUNDLE` khi không truyền hai tùy chọn này.

Sau bảng, lỗi ngoài kỳ vọng có phần `Error`, `Detail`, `Action`: phân biệt lỗi certificate, TLS handshake, DNS, proxy, connection refused, connect timeout, read timeout; lỗi S3 có code và message từ server. JSONL lưu chi tiết theo request, summary JSON lưu danh sách chẩn đoán; CSV vẫn là bảng tổng hợp. Credentials đã nhập và query URL được che trong chi tiết lỗi.

Ví dụ minh họa:

```text
Error: TLS_CERTIFICATE
Detail: SSLError: SSL validation failed ... CERTIFICATE_VERIFY_FAILED ... self-signed certificate
Action: Certificate verification failed. Check expiry/hostname/CA; use --ca-bundle CA.pem or --insecure for a self-signed lab site.
```

`NETWORK` nghĩa là chưa nhận HTTP response, không phải mã HTTP 500. `--insecure` không khắc phục DNS, firewall, sai port hoặc sai credentials.

Tham khảo tham số TLS `verify`: [Boto3 Session client](https://docs.aws.amazon.com/boto3/latest/reference/core/session.html).

## 5. Chạy nhiều user từ file

Sao chép file mẫu, sửa URL và credentials. `private_key` là S3 Secret access key. Giữ file chứa key ở máy chạy tool, không commit lên GitHub.

```bash
cp users.example.json users.json
chmod 600 users.json
nano users.json
bash run.sh --config users.json
# Kèm lưu kết quả riêng cho từng user
bash run.sh --config users.json --save
```

Ví dụ cấu trúc:

```json
{
  "url": "https://s3.example.com",
  "insecure": true,
  "error_requests": 50,
  "users": [
    {"name": "user-a", "access_key": "ACCESS_A", "private_key": "SECRET_A"},
    {"name": "user-b", "access_key": "ACCESS_B", "private_key": "SECRET_B", "error_requests": 100}
  ]
}
```

`error_requests` ở cấp ngoài là mặc định cho mỗi user; giá trị trong user ghi đè mặc định. Ví dụ trên gửi 50 request lỗi cho user-a và 100 cho user-b, chưa tính setup/cleanup. `name` là nhãn hiển thị, không phải UID đã được xác minh; bỏ trống trường này sẽ dùng user-001, user-002. Mỗi tên phải duy nhất.

Chế độ file không hỏi nhập tay. `insecure` mặc định `false`; đặt `true` để bỏ xác minh certificate và chỉ nhận một thông báo đầu lần chạy. Cảnh báo `InsecureRequestWarning` lặp được ẩn riêng trong lần chạy bypass, các cảnh báo khác vẫn giữ nguyên. Điều này cũng áp dụng khi chọn `y` trong chế độ nhập tay.

Nếu dùng CA riêng, đặt `"ca_bundle": "lab-ca.pem"` và `"insecure": false`. Đường dẫn CA tương đối tính từ thư mục chứa file JSON. Không truyền thêm `--insecure` hoặc `--ca-bundle` khi có `--config`; TLS được lấy từ file để tránh mâu thuẫn cấu hình. URL dùng chung cho các user trong một file.

Tool kiểm tra toàn bộ file trước khi gửi request, chạy các user tuần tự, hiển thị bảng từng user và bảng tổng kết cuối. User bị lỗi được đánh dấu FAIL và tiếp tục user kế tiếp; Ctrl+C trong workload dừng batch sau bước cleanup hiện tại. Chạy batch trả exit code 1 nếu có user không đạt hoặc bị ngắt.

`bash run.sh --config users.json --save results/batch.jsonl` tạo `batch-user-001.jsonl`, `batch-user-001.csv`, `batch-user-001.summary.json`, rồi các file tương ứng cho user-002. JSONL và summary có nhãn user để đối chiếu. Không lưu lại credentials vào kết quả; không ghi đè file đã tồn tại. Không dùng `--save` thì chỉ hiển thị bảng. Đường dẫn config tương đối được tính từ thư mục tool, hoặc dùng đường dẫn tuyệt đối.

## 6. Mô phỏng cache MISS/HIT

Trong chế độ nhập tay, sau số request lỗi sẽ có câu hỏi:

```text
Number of error requests: 0
Number of cache GET requests [10]: 20
```

Nhập 0 ở số cache GET nếu không muốn kiểm tra cache. Có thể truyền `--cache-requests 20` để không hỏi lại. Với file JSON, thêm `"cache_requests": 20` ở cấp ngoài hoặc từng user. File cũ không có trường này mặc định chạy 0 cache GET; file mẫu mới có 10. `error_requests` thiếu được hiểu là 0; tổng hai số của mỗi user phải lớn hơn 0.

```json
{
  "url": "https://s3.example.com",
  "insecure": true,
  "error_requests": 0,
  "cache_requests": 20,
  "users": [
    {"name": "user-a", "access_key": "ACCESS_A", "private_key": "SECRET_A"}
  ]
}
```

```bash
bash run.sh --config users.json --save
```

Tool thử bật versioning **chỉ trên bucket tạm mới tạo**, rồi upload object nhỏ. Version ID giúp đáp ứng điều kiện validator của mẫu cache advanced cũ. Nếu không được cấp quyền bật versioning, vẫn thử GET và báo trạng thái thực tế; không đổi policy hoặc mở public. Tool GET object lần đầu (`cold-get`) rồi lặp lại cùng URL (`repeat-get`), đọc hết body và kiểm tra nội dung trước khi ghi kết quả. Cache chạy trước workload lỗi; setup và cleanup vẫn tính riêng. Nếu không tạo được object riêng, cache test bị bỏ qua và kết quả request không đạt.

Cleanup xóa đúng VersionId trả về từ PUT rồi xóa bucket tạm. Nếu versioning đã bật nhưng PUT không trả VersionId, tool giữ object để kiểm tra và báo kết quả cleanup; không xóa tùy tiện các version khác.

Bảng terminal và CSV thêm cột `Cache`; JSONL lưu trạng thái và header cache quan sát được. Summary thêm số GET cache, phân bố trạng thái, versioning và kết quả quan sát:

- `HIT_AND_MISS_OBSERVED`: có cả MISS và HIT trên các GET 200 với body đúng.
- `HIT_AND_MISS_NOT_CONFIRMED`: chưa đủ bằng chứng, kể cả chỉ thấy BYPASS hoặc UNKNOWN.
- `UNKNOWN`: không có header hỗ trợ, giá trị không nhận diện được hoặc nhiều header mâu thuẫn. Không suy ra HIT từ tốc độ, `Age`, hoặc thứ tự request.

Đọc các header đơn giản `X-Cache-Status`, `X-Cache`, `X-Proxy-Cache`, `X-S3-Cache`, `CF-Cache-Status` có giá trị chính xác HIT/MISS/BYPASS/EXPIRED/STALE/UPDATING/REVALIDATED/DYNAMIC. Các chuỗi nhiều tầng như `HIT, MISS` được giữ trong log nhưng phân loại UNKNOWN. Gateway cần trả header phản ánh trạng thái cache thực của request; tool không tự chỉnh gateway. `Cache-Status` theo chuẩn có cú pháp nhiều thành phần chưa được phân tích.

**Vì sao hệ thống cũ có thể vẫn BYPASS:** mẫu public bỏ qua request có chữ ký và chỉ cache bucket trong allowlist. Mẫu advanced cần version ID hoặc checksum hợp lệ; còn phụ thuộc response cache-control, kích thước và validator. Versioning của bucket test chỉ đáp ứng một điều kiện, không đảm bảo tạo HIT. Tool giữ request ký, bucket private và không sửa cấu hình cache hệ thống. Tham khảo [Nginx cache bypass](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_bypass).

PASS trong bảng batch/exit code 0 nghĩa các request nhận status/body đúng và cleanup hoàn tất, **không đồng nghĩa cache đạt HIT/MISS**. Xem riêng cột `Cache observation`. Các bộ đếm cache chỉ phản ánh header, không phải bằng chứng giảm I/O RGW; mẫu Lua advanced cũ vẫn xác thực qua RGW mỗi lần.

## Giới hạn cần biết khi đối chiếu

Canonical owner ID là định danh S3 server trả về, **không được xem là RGW UID đã xác minh**. Tool không truy vấn ClickHouse và không kết luận thống kê phía server đúng/sai. Thời gian và request ID trong JSONL giúp bạn tự đối chiếu.

Không thể đảm bảo tạo mã 500 trên hệ thống khỏe mạnh chỉ bằng thông tin S3 thông thường; tool không giả lập status hoặc gây hỏng backend để đạt mã 500. Các 5xx phát sinh thực tế vẫn được ghi nhận, nhưng được đánh dấu ngoài kỳ vọng của case. Một bộ credentials không đủ kiểm tra truy cập chéo hai UID. HTTPS xác minh certificate mặc định; CA riêng có thể cấu hình qua `AWS_CA_BUNDLE`. Region ký mặc định `us-east-1`; endpoint cần hỗ trợ cấu hình S3 tương ứng.

Exit code: `0` = workload đạt đủ lỗi và case dự kiến, cleanup thành công; `1` = workload/cleanup chưa đạt hoặc đã ngắt; `2` = đầu vào/file không hợp lệ; `130` = hủy khi đang nhập.

Tham khảo hành vi GET/Range/If-Match: [Boto3 GetObject](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/get_object.html).

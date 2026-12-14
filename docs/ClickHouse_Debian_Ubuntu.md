# Cài đặt ClickHouse trên Debian và Ubuntu

Dùng package `deb` chính thức (pre-compiled).

## 1. Khuyến nghị trước khi cài

- [ ] Production: **tắt swap**
- [ ] Ổ đĩa: binary cần tối thiểu **2.5 GB**
- [ ] Cluster: mạng tối thiểu **10 Gbit** (distributed query + replication)
- [ ] Ước tính dung lượng data:
    - [ ] Lấy mẫu → tính row size trung bình × số row
    - [ ] Nhân hệ số nén (clickstream thường nén 6–10x) – load mẫu vào CH để đo thực tế
    - [ ] Nhân số replica

Chi tiết: https://clickhouse.com/docs/guides/oss/best-practices/sizing-and-hardware-recommendations

## 2. Thêm APT repo

```bash
# Gói phụ thuộc
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg

# GPG key
curl -fsSL 'https://packages.clickhouse.com/rpm/lts/repodata/repomd.xml.key' | sudo gpg --dearmor -o /usr/share/keyrings/clickhouse-keyring.gpg

# Kiến trúc
ARCH=$(dpkg --print-architecture)

# Thêm repo
echo "deb [signed-by=/usr/share/keyrings/clickhouse-keyring.gpg arch=${ARCH}] https://packages.clickhouse.com/deb stable main" | sudo tee /etc/apt/sources.list.d/clickhouse.list

sudo apt-get update
```

- Đổi `stable` → `lts` nếu muốn bản LTS
- Có thể tải .deb thủ công: https://packages.clickhouse.com/deb/pool/main/c/

### Cách cũ (distro cũ, dùng apt-key)

```bash
sudo apt-get install apt-transport-https ca-certificates dirmngr
sudo apt-key adv --keyserver hkp://keyserver.ubuntu.com:80 --recv 8919F6BD2B48D754
echo "deb https://packages.clickhouse.com/deb stable main" | sudo tee /etc/apt/sources.list.d/clickhouse.list
sudo apt-get update
```

## 3. Cài server + client

```bash
sudo apt-get install -y clickhouse-server clickhouse-client
```

## 4. Chạy

```bash
sudo service clickhouse-server start
clickhouse-client                 # không password
clickhouse-client --password      # nếu đã đặt password
```

## 5. ClickHouse Keeper (standalone)

> [!TIP]
> Production: chạy Keeper trên **node riêng**. Test: chạy chung server với ClickHouse Server thì **không cần cài** – đã đi kèm sẵn.

```bash
sudo apt-get install -y clickhouse-keeper
```

## 6. Enable + start Keeper

```bash
sudo systemctl enable clickhouse-keeper
sudo systemctl start clickhouse-keeper
sudo systemctl status clickhouse-keeper
```

## Các package deb

| Package                        | Chức năng                                                                   |
| ------------------------------ | --------------------------------------------------------------------------- |
| `clickhouse-common-static`     | Binary đã compile                                                           |
| `clickhouse-server`            | Symlink server + config mặc định                                            |
| `clickhouse-client`            | Symlink client/tools + config client                                        |
| `clickhouse-common-static-dbg` | Binary kèm debug info                                                       |
| `clickhouse-keeper`            | Keeper trên node riêng (+ config mặc định); không cần nếu chạy chung server |

> [!NOTE]
> Cài version cố định: **tất cả package phải cùng version**
> 
> ```bash
> sudo apt-get install clickhouse-server=21.8.5.7 clickhouse-client=21.8.5.7 clickhouse-common-static=21.8.5.7
> ```

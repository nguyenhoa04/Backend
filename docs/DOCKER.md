# 🐳 Docker Deployment Guide

Hướng dẫn này dành cho người muốn **chạy backend bằng Docker** thay vì cài đặt môi trường Python thủ công.

---

## Mục lục

- [Yêu cầu hệ thống](#yêu-cầu-hệ-thống)
- [Cấu trúc Docker](#cấu-trúc-docker)
- [Bắt đầu nhanh](#bắt-đầu-nhanh)
- [Biến môi trường](#biến-môi-trường)
- [Dữ liệu & Volume](#dữ-liệu--volume)
- [Chạy với Redis](#chạy-với-redis)
- [Các lệnh thường dùng](#các-lệnh-thường-dùng)
- [Kiểm tra hoạt động](#kiểm-tra-hoạt-động)
- [Troubleshooting](#troubleshooting)

---

## Yêu cầu hệ thống

| Công cụ | Phiên bản tối thiểu |
|---------|---------------------|
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | 24.x trở lên |
| [Docker Compose](https://docs.docker.com/compose/) | v2.x (tích hợp sẵn trong Docker Desktop) |

> [!NOTE]
> Không cần cài Python, pip hay bất kỳ dependency nào khác trên máy host.

---

## Cấu trúc Docker

```
Backend/
├── backend/
│   ├── Dockerfile      # Multi-stage build (builder + runtime)
│   ├── entrypoint.sh   # Chạy migration → khởi động Uvicorn
├── .dockerignore       # Loại bỏ file không cần thiết khi build
└── docker-compose.yml  # Orchestrate services
```

**Luồng khởi động:**
```
docker compose up
       │
       ▼
  Build image (lần đầu)
       │
       ▼
  entrypoint.sh
       │
       ├── alembic upgrade head   ← Áp dụng DB migrations tự động
       │
       └── uvicorn main:app       ← Khởi động API server
```

---

## Bắt đầu nhanh

### Bước 1 — Clone repository

```bash
git clone <repository-url>
cd Backend
```

### Bước 2 — Cấu hình biến môi trường (tùy chọn)

Với môi trường **development/demo**, có thể bỏ qua bước này — tất cả giá trị đã có mặc định hợp lý.

Với **production**, tạo file `.env` trong thư mục `Backend/`:

```bash
# Tạo từ file mẫu
cp .env.example .env
```

Sau đó chỉnh sửa ít nhất 3 giá trị quan trọng:

```env
SECRET_KEY=<chuỗi ngẫu nhiên dài ít nhất 32 ký tự>
PI_SHARED_API_KEY=<api-key-cho-raspberry-pi>
DATABASE_URL=sqlite:////app/data/smart_vending.db
```

> [!CAUTION]
> **Không commit file `.env` lên Git.** File này đã được liệt kê trong `.gitignore` và `.dockerignore`.

### Bước 3 — Build và chạy

```bash
docker compose up --build
```

- Lần đầu build có thể mất **1–3 phút** (tải image và cài dependencies).
- Các lần sau sẽ dùng cache, khởi động rất nhanh.

### Bước 4 — Kiểm tra

Mở trình duyệt:

| Địa chỉ | Mô tả |
|---------|-------|
| `http://localhost:8000/health` | Health check |
| `http://localhost:8000/docs` | Swagger UI (API docs tương tác) |
| `http://localhost:8000/redoc` | ReDoc |

---

## Biến môi trường

Tất cả biến môi trường được cấu hình trong `docker-compose.yml`. Bạn có thể **override** bằng cách:

1. Tạo file `.env` bên cạnh `docker-compose.yml`
2. Hoặc truyền trực tiếp khi chạy: `SECRET_KEY=xxx docker compose up`

| Biến | Mặc định | Mô tả |
|------|----------|-------|
| `SECRET_KEY` | `change-me-in-production` | **⚠️ Thay đổi trong production** — dùng để ký JWT |
| `PI_SHARED_API_KEY` | `demo-pi-key` | API key cho Raspberry Pi |
| `DATABASE_URL` | `sqlite:////app/data/smart_vending.db` | Đường dẫn database (trong volume) |
| `DEBUG` | `false` | Bật/tắt debug mode |
| `AUTO_CREATE_TABLES` | `false` | Tạo bảng tự động (dùng Alembic thay thế) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Thời hạn access token |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Thời hạn refresh token |
| `QR_TOKEN_TTL_MINUTES` | `5` | Thời hạn QR token |
| `REDIS_ENABLED` | `false` | Bật/tắt Redis cache |
| `REDIS_URL` | `redis://redis:6379/0` | Địa chỉ Redis (dùng khi `REDIS_ENABLED=true`) |

---

## Dữ liệu & Volume

Database SQLite được lưu trong **Docker volume** `db_data`, không bị mất khi container dừng hoặc xóa.

```
Docker volume: db_data
    └── /app/data/smart_vending.db   ← File database thực tế
```

**Backup database:**

```bash
# Copy database ra máy host
docker compose cp api:/app/data/smart_vending.db ./backup_$(date +%Y%m%d).db
```

**Restore database:**

```bash
docker compose cp ./backup_20260606.db api:/app/data/smart_vending.db
```

**Xóa toàn bộ dữ liệu** (reset sạch):

```bash
docker compose down -v    # ⚠️ Xóa cả volume — mất toàn bộ dữ liệu
```

---

## Chạy với Redis

Redis được cấu hình dưới dạng **Docker Compose profile** — chỉ khởi động khi được yêu cầu.

### Bật Redis

```bash
docker compose --profile redis up --build
```

Sau đó, trong `docker-compose.yml` hoặc file `.env`, đặt:

```env
REDIS_ENABLED=true
```

Hoặc chỉnh sửa trực tiếp trong `docker-compose.yml`:

```yaml
environment:
  REDIS_ENABLED: "true"
```

> [!NOTE]
> Redis chỉ là **live cache** không bắt buộc. Database luôn là nguồn dữ liệu chính xác. Tắt Redis không ảnh hưởng đến tính đúng đắn của dữ liệu.

---

## Các lệnh thường dùng

### Khởi động & Dừng

```bash
# Khởi động (chạy nền)
docker compose up -d --build

# Khởi động (xem log trực tiếp)
docker compose up --build

# Dừng container (giữ nguyên dữ liệu)
docker compose down

# Dừng và xóa toàn bộ dữ liệu (reset)
docker compose down -v
```

### Xem log

```bash
# Log realtime của API
docker compose logs -f api

# 50 dòng log gần nhất
docker compose logs --tail=50 api
```

### Chạy lệnh trong container

```bash
# Mở shell trong container đang chạy
docker compose exec api sh

# Chạy Alembic migration thủ công
docker compose exec api alembic upgrade head

# Chạy seed script
docker compose exec api python scripts/seed_demo.py

# Chạy tests
docker compose exec api python -m pytest -q
```

### Quản lý image

```bash
# Rebuild image (sau khi thay đổi code)
docker compose build --no-cache

# Xem danh sách image
docker images | grep smart-vending

# Xóa image cũ
docker rmi smart-vending-backend:latest
```

---

## Kiểm tra hoạt động

### Health check tự động

Container tự kiểm tra sức khỏe mỗi 30 giây. Xem trạng thái:

```bash
docker compose ps
```

Kết quả mong đợi:

```
NAME                  STATUS              PORTS
smart_vending_api     Up (healthy)        0.0.0.0:8000->8000/tcp
```

### Kiểm tra thủ công

```bash
# Health endpoint
curl http://localhost:8000/health
# → {"status":"healthy"}

# Root endpoint
curl http://localhost:8000/
# → {"app":"Smart Grab-and-Go Vending Cabinet System","status":"ok","docs":"/docs"}
```

### Truy cập từ thiết bị khác (cùng mạng LAN)

Thay `localhost` bằng IP máy tính đang chạy Docker:

```bash
# Lấy IP máy (macOS/Linux)
ipconfig getifaddr en0

# Ví dụ: Raspberry Pi gọi backend tại
http://192.168.1.100:8000/api/v1/...
```

---

## Troubleshooting

### ❌ `Cannot connect to the Docker daemon`

Docker Desktop chưa được khởi động.

```bash
# macOS: Mở Docker Desktop từ Applications
open -a Docker
# Chờ Docker khởi động xong (~30 giây) rồi thử lại
```

---

### ❌ Port 8000 đã được sử dụng

```bash
# Tìm process đang dùng port 8000
lsof -i :8000

# Đổi port trong docker-compose.yml
ports:
  - "8080:8000"   # Truy cập tại localhost:8080
```

---

### ❌ Migration thất bại khi khởi động

```bash
# Xem log chi tiết
docker compose logs api

# Chạy migration thủ công để xem lỗi
docker compose exec api alembic upgrade head
```

---

### ❌ Database bị lỗi / muốn reset

```bash
# Xóa volume và tạo lại
docker compose down -v
docker compose up --build
```

---

### ❌ Code thay đổi nhưng container không cập nhật

```bash
# Rebuild lại image
docker compose build --no-cache api
docker compose up -d
```

---

> Xem thêm tài liệu tổng quan tại [README.md](README.md)
> Xem tích hợp Raspberry Pi tại [docs/raspberry-pi-integration.md](docs/raspberry-pi-integration.md)

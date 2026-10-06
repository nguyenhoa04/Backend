# Kiến trúc database Smart Vending

Tài liệu này mô tả schema đến migration `20260928_0013`. Database hiện dùng SQLite cho môi trường local/demo; ORM và migration dùng SQLAlchemy 2 + Alembic nên có thể chuyển sang PostgreSQL khi triển khai nhiều tủ hoặc nhiều tiến trình backend.

## Sơ đồ tổng thể

```mermaid
erDiagram
    USERS ||--o| WALLETS : owns
    USERS ||--o{ REFRESH_TOKENS : authenticates
    USERS ||--o{ SHOPPING_SESSIONS : starts
    USERS ||--o{ ORDERS : places
    USERS ||--o{ INVENTORY_MOVEMENTS : acts

    CABINETS ||--o{ CABINET_SHELVES : contains
    CABINET_SHELVES ||--o{ CABINET_SLOTS : contains
    PRODUCTS ||--o{ CABINET_SLOTS : assigned_to
    CABINETS ||--o{ CABINET_INVENTORY : stocks
    PRODUCTS ||--o{ CABINET_INVENTORY : identifies

    CABINETS ||--o{ SHOPPING_SESSIONS : hosts
    SHOPPING_SESSIONS ||--o| SESSION_CARTS : has_current
    SESSION_CARTS ||--o{ SESSION_CART_ITEMS : contains
    PRODUCTS ||--o{ SESSION_CART_ITEMS : identifies
    SHOPPING_SESSIONS ||--o{ SESSION_CART_SNAPSHOTS : audits

    SHOPPING_SESSIONS ||--o| ORDERS : produces
    ORDERS ||--o{ ORDER_ITEMS : contains
    PRODUCTS ||--o{ ORDER_ITEMS : identifies
    WALLETS ||--o{ WALLET_TRANSACTIONS : records
    ORDERS ||--o{ WALLET_TRANSACTIONS : paid_by

    CABINETS ||--o{ CABINET_REFILL_LOGS : receives
    CABINET_REFILL_LOGS ||--o{ CABINET_REFILL_LOG_ITEMS : contains
    CABINET_INVENTORY ||--o{ INVENTORY_MOVEMENTS : changes
    PRODUCTS ||--o{ INVENTORY_MOVEMENTS : identifies
    SHOPPING_SESSIONS ||--o{ INVENTORY_MOVEMENTS : explains
    ORDERS ||--o{ INVENTORY_MOVEMENTS : explains

    CABINETS ||--o{ DEVICE_EVENTS : emits
    SHOPPING_SESSIONS ||--o{ DEVICE_EVENTS : groups
    SHOPPING_SESSIONS ||--o{ DEVICE_TELEMETRY_RAW : groups
```

## Các nhóm bảng

### Tài khoản và phân quyền

| Bảng | Trách nhiệm |
| --- | --- |
| `users` | Tài khoản chung cho khách hàng, admin và operator. `role` nhận `user`, `admin`, `operator`; mật khẩu chỉ lưu ở `password_hash`. |
| `refresh_tokens` | Phiên đăng nhập dài hạn, hỗ trợ thu hồi token. |
| `registration_qr_tokens` | QR do admin tạo để đăng ký hoặc cấp quyền theo tủ. |
| `qr_access_tokens` | QR truy cập tủ của một user, có hạn dùng và trạng thái sử dụng. |

Admin không có bảng tài khoản riêng. Admin là một bản ghi trong `users` với `role = admin`; cách này giữ đăng nhập và audit thống nhất.

### Sản phẩm, tủ và phần cứng tương lai

| Bảng | Trách nhiệm |
| --- | --- |
| `products` | Danh mục sản phẩm dùng chung: SKU, tên, lớp AI, đơn vị, giá, khối lượng, tolerance và thống kê calibration, ảnh, trạng thái. |
| `cabinets` | Tủ bán hàng và thông tin xác thực thiết bị. |
| `cabinet_inventory` | Số lượng hiện tại của từng product trong từng tủ. Các cột tên/giá cũ được giữ để tương thích API hiện tại; `product_id` là liên kết chuẩn. |
| `cabinet_shelves` | Kệ vật lý trong một tủ. |
| `cabinet_slots` | Ô sản phẩm trên kệ; có `sensor_channel`, `capacity` và `camera_roi_json`. Pi hiện dùng shelf/ROI JSON deploy-time; các bảng layout chưa phải runtime config API của Pi. |
| `inventory_movements` | Sổ kho bất biến: số lượng trước/sau, lượng tăng/giảm, loại biến động, order/session/refill/admin liên quan. |
| `cabinet_refill_logs` | Một lần admin nhập hàng vào tủ. |
| `cabinet_refill_log_items` | Chi tiết sản phẩm và số lượng của lần nhập hàng. |

Bốn SKU được lắp trong tủ demo là `milo_180ml`, `pepsi_can_330ml`,
`pocky_strawberry_38g` và `nabati_cheese_50g`; kệ 2 chỉ còn Nabati/Pocky.
TH Milk giữ bản ghi product/lịch sử và label AI nhưng không còn stock/slot demo.
Trường `ai_class` dùng label model (`milo`, `pepsi`, `pocky`, `nabati`). Chúng được seed vào hai shelf với unit
`box`, `can` hoặc `pack`; catalog cũ được giữ inactive để bảo toàn lịch sử.

### Mua hàng, giỏ hàng và thanh toán

| Bảng | Trách nhiệm |
| --- | --- |
| `shopping_sessions` | Một lần user mở tủ và mua hàng; giữ trạng thái từ cấp quyền đến hoàn tất/hủy. |
| `session_carts` | Giỏ hàng hiện tại của session, được cập nhật sau mỗi confirmed PICKUP/RETURN và vẫn còn sau khi backend restart. |
| `session_cart_items` | Các sản phẩm hiện có trong giỏ hàng hiện tại. |
| `session_cart_snapshots` | Lịch sử snapshot bất biến để debug/audit dữ liệu Pi hoặc AI. |
| `orders` | Đơn hàng được chốt từ session; một session tối đa một order. |
| `order_items` | Ảnh chụp SKU, tên, giá, số lượng tại thời điểm mua để lịch sử không đổi khi catalog đổi. |
| `wallets` | Số dư ví của user; một user tối đa một ví. |
| `wallet_transactions` | Sổ giao dịch nạp tiền, thanh toán, hoàn tiền và điều chỉnh; liên kết user/session/order. |
| `idempotency_keys` | Ngăn request được gửi lặp tạo giao dịch hoặc đơn hàng trùng. |

### Event và telemetry

| Bảng | Trách nhiệm |
| --- | --- |
| `device_events` | Event nghiệp vụ từ thiết bị: lifecycle events và confirmed `product_interaction`. Unique `(cabinet_id, correlation_id)` bảo vệ replay. |
| `device_telemetry_raw` | Hardware status và raw weight telemetry để quan sát/hiệu chỉnh; dữ liệu này không tự nhận diện SKU. |

## Luồng dữ liệu tồn kho

1. Admin nhập hàng: cập nhật `products` và `cabinet_inventory`, tạo `cabinet_refill_logs`, `cabinet_refill_log_items`, rồi ghi một movement loại `refill`.
2. Pi gửi confirmed `product_interaction`: backend kiểm tra SKU/inventory rồi cập nhật `session_carts` + `session_cart_items` idempotently. Compatibility temp-cart telemetry vẫn có thể ghi cart snapshot và upsert current cart.
3. Khi đóng cửa/chốt giỏ: backend tạo `orders` + `order_items`, trừ `cabinet_inventory`, ghi movement loại `sale`, rồi chuyển cart sang `finalized`.
4. Thanh toán: backend cập nhật `wallets`, ghi `wallet_transactions` và hoàn tất session/order.

## Migration và kiểm tra

```bash
cd /Users/thanhhoa/Documents/Backend
source .venv313/bin/activate
alembic current
alembic upgrade head
pytest -q tests
```

Migration `20260914_0011` tạo catalog/layout/persistent-cart foundation. Migration
`20260928_0013` thêm product weight calibration fields, enum
`product_interaction` và unique correlation index cho device events.

Trước khi chạy migration trên dữ liệu thật, luôn sao lưu file SQLite. Khi chuyển sang PostgreSQL, giữ nguyên models/migrations nhưng cần kiểm thử migration trên một bản sao database staging trước khi production.

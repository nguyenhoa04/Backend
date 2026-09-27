# MASTER PROJECT CONTEXT
# Smart Vending Machine / Smart Grab-and-Go Cabinet

> Cập nhật trạng thái: 2026-09-26  
> Workspace: `/Users/thanhhoa/Documents/Backend`  
> Tài liệu này là nguồn context chính cho các phiên phát triển tiếp theo. Khi tài liệu và source code khác nhau, phải kiểm tra source code và cập nhật lại tài liệu; không được giả định tài liệu cũ đúng hơn implementation.

## 1. Mục tiêu dự án

Đây là hệ thống tủ bán hàng thông minh theo mô hình Grab-and-Go:

1. Người dùng đăng nhập và quét QR của tủ.
2. Backend tạo shopping session và cho phép mở tủ.
3. Raspberry Pi nhận session đang chờ và gửi lệnh mở khóa cho ESP32 qua UART.
4. Người dùng trực tiếp lấy hoặc đặt lại sản phẩm.
5. Lớp phần cứng/edge xác định thay đổi sản phẩm.
6. Raspberry Pi gửi trạng thái giỏ hàng tạm thời lên backend.
7. Ứng dụng hiển thị giỏ hàng gần real-time.
8. Khi tủ đóng, Raspberry Pi gửi `cart_ready` và finalize cart.
9. Backend kiểm tra lại sản phẩm, giá, tồn kho, tạo đơn hàng và thanh toán.

Đây không phải loại vending machine bấm nút rồi máy nhả sản phẩm.

Mục tiêu dài hạn vẫn là:

- Computer Vision chạy tại edge trên Raspberry Pi 4;
- camera Logitech C270;
- Edge Impulse với model `.eim`;
- kết hợp AI, loadcell, ROI/vị trí và thời gian sự kiện;
- cảm biến cửa thật;
- thanh toán tiền thật qua PayOS;
- backend và database là nguồn dữ liệu nghiệp vụ có thẩm quyền.

## 2. Quyết định kiến trúc bắt buộc giữ

Phân tách hệ thống phải giữ như sau:

```text
Camera / Loadcell / Door sensor
              ↓
Raspberry Pi / Edge inference / Event fusion
              ↓
UART + HTTP
              ↓
Backend business rules
              ↓
Database
              ↓
Flutter application
```

Các nguyên tắc:

- AI không điều khiển UI trực tiếp.
- AI không quyết định tên, giá hoặc trạng thái active của sản phẩm.
- Thiết bị không được gửi giá có tính authoritative.
- Backend/database là nguồn sự thật cho SKU, tên, giá, tồn kho, cart, order và payment.
- Ứng dụng không phụ thuộc trực tiếp vào Edge Impulse, `.eim`, camera hoặc loại model AI.
- Không dùng MQTT trong kiến trúc hiện tại.
- Không thay HTTP bằng WebSocket nếu chưa có yêu cầu và đánh giá cụ thể.
- Không tạo Product Event API mới khi luồng temp-cart/finalize hiện tại vẫn đáp ứng được yêu cầu.
- Ưu tiên mở rộng code đang hoạt động thay vì viết lại hệ thống.

## 3. Công nghệ đang sử dụng

### Backend

- Python 3
- FastAPI
- SQLAlchemy 2
- Alembic
- Pydantic 2
- JWT access token + refresh token
- SQLite cho môi trường demo hiện tại
- Có driver PostgreSQL để triển khai pilot/production
- Redis là tùy chọn và đang tắt mặc định
- Pytest cho automated tests

### Mobile application

- Flutter/Dart
- Riverpod
- Dio HTTP client
- GoRouter
- `mobile_scanner` cho QR
- secure storage cho token
- REST polling; chưa dùng WebSocket/Socket.IO

### Edge và firmware

- Raspberry Pi gateway viết bằng Python
- UART giữa Raspberry Pi và ESP32
- HTTP giữa Raspberry Pi và backend
- Durable SQLite queue tại Pi để retry request
- ESP-IDF firmware trên ESP32
- HX711 + loadcell
- Relay/lock controller

## 4. Danh mục sản phẩm hiện tại

Danh mục đang bán hiện tại gồm năm sản phẩm đồ uống đóng hộp:

| SKU nghiệp vụ | AI class label | Tên hiển thị | Đơn vị DB | Giá mặc định | Khối lượng cấu hình | Sai số |
|---|---|---|---|---:|---:|---:|
| `milo` | `milo` | Milo | `box` | 12.000 VND | 110 g | ±10 g |
| `th_milk` | `th_milk` | TH Milk | `box` | 12.000 VND | 113 g | ±10 g |
| `ovaltine` | `ovaltine` | Ovaltine | `box` | 12.000 VND | 183 g | ±10 g |
| `vinamilk_chocolate` | `vinamilk_chocolate` | Vinamilk Chocolate | `box` | 12.000 VND | 188 g | ±10 g |
| `vinamilk_less_sugar` | `vinamilk_less_sugar` | Vinamilk Less Sugar | `box` | 12.000 VND | 187 g | ±10 g |

AI class label phải khớp chính xác với output của model đã train. Catalog mới dùng cùng một giá trị cho SKU nghiệp vụ và AI label. Model `.eim` cũ có sáu label không còn tương thích và phải được thay bằng model đã train cho năm label mới.

Các giá trị trên là cấu hình demo, chưa phải giá hoặc khối lượng vĩnh viễn. Trước khi chạy với hàng thật phải:

- xác nhận đúng dung tích/quy cách bao bì;
- cân nhiều mẫu thực tế;
- cập nhật `unit_weight_grams` và tolerance;
- kiểm tra độ lặp lại của loadcell trong tủ thật.

Các SKU cũ (`banana`, `orange`, `red_apple`, `dragon_fruit`, `kiwi`, `fanta_orange`, `coca_cola`, `mirinda`, `pepsi`, `th_true_milk`, `pocky_strawberry`) được giữ trong database ở trạng thái inactive để bảo toàn lịch sử, nhưng không còn trong tồn kho đang bán.

Nguồn catalog hiện tại:

- Backend/demo seed: `app/core/demo_product_catalog.py`
- Pi gateway: `pi_gateway/product_catalog.py`
- Legacy Raspberry Pi demo: `raspberry_pi/product_catalog.py`
- Mock simulator: `raspberry_pi/mock_pi_simulator.py`
- Flutter visual mapping: `smart_vending_app/lib/shared/presentation/product_visuals.dart`

Hiện catalog vẫn bị lặp giữa backend và Pi. Mục tiêu tiếp theo là để Pi lấy catalog theo tủ từ backend hoặc từ một cấu hình triển khai được đồng bộ, thay vì phải sửa nhiều file.

## 5. Database và domain model hiện tại

Database đã có các nhóm dữ liệu chính:

- users, roles và trạng thái user;
- refresh tokens;
- registration QR tokens và cabinet QR access tokens;
- cabinets và device credentials theo từng cabinet;
- products;
- cabinet inventory;
- cabinet shelves;
- cabinet slots;
- refill logs và refill log items;
- inventory movements;
- shopping sessions;
- device events;
- raw device telemetry;
- session cart snapshots;
- persistent session carts và cart items;
- orders và order items;
- wallets;
- wallet transactions;
- payment attempts;
- idempotency keys.

`Product` hiện có:

- `id`
- `sku`
- `name`
- `ai_class`
- `unit`
- `unit_price`
- `unit_weight_grams`
- `image_url`
- `is_active`

`CabinetSlot` đã có nền tảng cho cấu hình phần cứng:

- `shelf_id`
- `product_id`
- `slot_code`
- `sensor_channel`
- `capacity`
- `camera_roi_json`
- `is_active`

Schema shelf/slot đã tồn tại nhưng chưa được Pi gateway sử dụng làm nguồn cấu hình runtime.

## 6. Backend API hiện tại

Backend đã có các nhóm route:

- `/auth`
- `/admin/cabinets`
- `/admin/products`
- `/admin/users`
- `/admin/inventory-movements`
- `/cabinets`
- `/users`
- `/wallets`
- `/qr-access`
- `/registration-qr`
- `/sessions`
- `/device-events`
- `/device-telemetry`
- `/device`
- `/live`
- `/orders`
- `/payments`

Luồng cart không tin dữ liệu giá/tên do Pi gửi. `CartInventoryService` resolve SKU theo inventory của cabinet và thay bằng product authoritative từ database trước khi lưu hoặc finalize.

Backend hiện hỗ trợ:

- authentication và refresh token;
- role-based authorization;
- cabinet-specific device credentials;
- static QR unlock và dynamic QR compatibility flow;
- session state machine;
- device event validation;
- temp-cart persistence;
- cart snapshot audit;
- inventory validation và trừ tồn kho;
- order creation;
- wallet payment/refund;
- payment attempt audit;
- idempotency cho các mutation quan trọng;
- admin quản lý user, product, cabinet, refill và inventory movement.

## 7. Luồng mở tủ hiện tại

Static QR flow đang là luồng chính:

```text
Flutter scan QR
  → POST /sessions/request-unlock
  → backend tạo session AUTHORIZED
  → Pi poll GET /device/pending-unlock khoảng mỗi 2 giây
  → Pi gửi UNLOCK qua UART
  → ESP32 mở khóa
  → Pi gửi unlock_sent
  → Pi hiện gửi door_opened fallback
  → session chuyển sang SHOPPING
```

Dynamic QR flow vẫn tồn tại để tương thích nhưng không phải luồng chính của app hiện tại.

## 8. TAKE/RETURN và cart hiện tại

Không có API riêng tên `product_taken` hoặc `product_returned`.

TAKE/RETURN được biểu diễn bằng thay đổi cart snapshot:

```text
ESP32 gửi shelf weight qua UART
  → Pi xử lý stable weight/delta
  → Pi cập nhật TempCart cục bộ
  → POST /device-telemetry/temp-cart
  → backend chuẩn hóa theo cabinet inventory
  → lưu SessionCartSnapshot
  → upsert SessionCart + SessionCartItem
  → lưu latest state trong process memory
  → ghi Redis cache nếu Redis được bật
```

Ứng dụng gọi:

```text
GET /device-telemetry/sessions/{session_id}/temp-cart
```

Màn hình active session poll cart mỗi 2 giây. Các màn hình session/order/wallet khác thường poll mỗi 5 giây. Hiện không có WebSocket hoặc Socket.IO.

## 9. Luồng đóng tủ, finalize và thanh toán

Luồng hiện tại:

```text
door_closed
  → Pi chờ finalize delay
  → gửi cart_ready
  → POST /sessions/{session_id}/finalize-cart
  → backend xác thực session + device cabinet
  → backend chuẩn hóa cart theo inventory
  → tạo order
  → trừ tồn kho và ghi inventory movement
  → mark persistent cart finalized
  → auto-pay bằng internal wallet nếu AUTO_PAY_ON_FINALIZE=true
```

Nếu thanh toán tự động thất bại, finalize cart và order vẫn được giữ; lỗi thanh toán không được làm Pi retry finalize và tạo trùng order.

## 10. Payment hiện tại

Payment hiện tại là internal wallet, chưa phải tiền thật:

- mock top-up cộng số dư trực tiếp;
- purchase trừ internal wallet;
- refund trả tiền vào internal wallet;
- có ledger balance-before/balance-after;
- có idempotency;
- có payment attempts;
- chỉ chủ sở hữu order được thanh toán;
- refund yêu cầu admin.

Chưa có:

- PayOS client;
- tạo payment link/QR ngân hàng;
- PayOS webhook;
- chữ ký webhook;
- trạng thái pending theo giao dịch ngân hàng;
- reconciliation với nhà cung cấp thanh toán;
- xử lý webhook trùng hoặc đến sai thứ tự.

PayOS là phase sau và không được gọi là đã hoàn thành.

## 11. Flutter application hiện tại

App đã có nền tảng cho:

- đăng ký/đăng nhập;
- refresh token;
- quét QR;
- yêu cầu mở tủ;
- hiển thị active session;
- hiển thị live cart;
- order history và order detail;
- wallet, mock top-up và transaction history;
- demo flow;
- admin dashboard;
- quản lý user;
- quản lý product;
- quản lý cabinet inventory/refill;
- inventory movement history.

Product data của flow chính được lấy từ backend inventory/API. Flutter chỉ giữ visual mapping nhẹ theo SKU để chọn emoji/màu. Product images hiện chưa đầy đủ cho năm sản phẩm mới; khi bổ sung ảnh nên ưu tiên `image_url` từ product API hoặc asset mapping có kiểm soát.

App hiện sử dụng REST polling:

- active cart: 2 giây;
- session/order/wallet: thường 5 giây.

Polling đủ cho demo hiện tại nhưng chưa phải realtime push.

## 12. Raspberry Pi gateway hiện tại

Pi gateway đã có:

- polling pending unlock;
- UART parser;
- lock/unlock commands;
- loadcell stable-window processing;
- product weight matching;
- local temp cart;
- TAKE và PUT_BACK mutation;
- push hardware status, weight và temp cart;
- cart finalization;
- heartbeat;
- retry;
- durable SQLite outbox queue;
- cabinet-specific device authentication.
- Edge Impulse image runner tùy chọn trên Raspberry Pi;
- giữ AI observation ổn định theo confidence và số frame;
- fusion AI label + stable weight delta trước khi mutate TempCart.

Hai nhánh nhận diện trọng lượng đang tồn tại:

### Direct loadcell mode

- bật mặc định;
- chỉ lấy phần tử đầu tiên trong Pi catalog;
- hiện phần tử đầu tiên là `milo`;
- chỉ phù hợp với một slot/shelf được biết trước chứa một loại sản phẩm;
- không nhận diện được năm loại sản phẩm trong một vùng cân chung.

### Stable weight delta matching

- gom một cửa sổ mẫu và yêu cầu spread đủ nhỏ;
- tính delta so với reference weight;
- pickup tìm trong toàn catalog;
- put-back chỉ tìm trong các SKU đang có trong cart;
- match theo `unit_weight_grams × quantity` và tolerance;
- kết quả không match được đánh dấu uncertain.

Hạn chế quan trọng:

- Milo và TH Milk có trọng lượng rất gần nhau;
- Ovaltine và hai sản phẩm Vinamilk có trọng lượng rất gần nhau;
- weight-only trên một loadcell chung không thể phân biệt đáng tin cậy các sản phẩm này;
- cần slot/loadcell riêng hoặc AI + ROI để giải quyết ambiguity.

## 13. ESP32 firmware và phần cứng hiện tại

Firmware hiện khai báo:

- `SHELF_COUNT = 3`;
- `ACTIVE_SHELF_COUNT = 1`;
- mỗi shelf dùng một HX711 tổng;
- moving-average window = 8;
- publish weight qua UART mỗi 500 ms;
- có `TARE`, `STATUS`, `PING` và `UNLOCK` command;
- lock tự đóng lại sau khoảng 5 giây.

Chỉ shelf 1 đang được đọc/publish. Offset/scale của shelf 2 và 3 vẫn là placeholder.

Firmware hiện chưa đọc cảm biến cửa thật:

- `STATUS` trả cố định `door=closed`;
- gateway gửi `door_opened` fallback sau khi gửi unlock;
- gateway dùng tín hiệu lock chuyển lại `locked` làm fallback cho `door_closed`.

Điều này đủ cho demo nhưng chưa đúng hành vi của tủ thật.

Context trước đây nói thiết kế mới nhất có hai shelf, trong khi firmware hiện khai báo ba và chỉ bật một. Không được giả định con số cuối cùng; phải chốt lại theo tủ vật lý trước khi mở rộng firmware.

## 14. Computer Vision, Edge AI và ROI

Mục tiêu AI vẫn là chạy tại edge trên Raspberry Pi 4:

```text
Logitech C270
  → capture frame
  → ROI theo shelf/slot
  → Edge Impulse `.eim`
  → detection label + confidence + bounding box
  → correlate với weight delta + sensor channel + timing
  → quyết định TAKE/RETURN
  → cập nhật TempCart hiện tại
```

Trạng thái source code hiện tại:

- file `.eim` không commit trong repository; bản test nằm trên Pi tại `~/models/drink-linux-aarch64-v2-impulse-#1.eim`;
- `pi_gateway/vision_runner.py` chạy camera qua Edge Impulse Python SDK trong background thread;
- model object detection 320×320 đã chạy trên C270 `/dev/video0`, inference khoảng 155 ms;
- `pi_gateway/ai_weight_fusion.py` map stable AI label sang SKU và kiểm tra weight residual trước khi cập nhật TempCart;
- event thiếu AI, AI quá cũ, label không map được hoặc không khớp cân sẽ thành `uncertain` và không tính tiền;
- chưa có ROI runtime mapping theo shelf/slot; `camera_roi_json` mới chỉ tồn tại trong database schema;
- fusion đã có automated tests nhưng chưa được xác nhận end-to-end trên tủ thật.

Catalog mới yêu cầu năm label `milo`, `th_milk`, `ovaltine`, `vinamilk_chocolate`, `vinamilk_less_sugar`. Source code và database dùng mapping label → SKU trực tiếp. Model `.eim` cũ phải được train/deploy lại và đánh giá trong ánh sáng, góc camera của tủ thật.

## 15. Authorization baseline

Baseline authorization tại `docs/API_AUTHORIZATION.md` là quyết định kiến trúc cần giữ:

- public chỉ gồm health, auth/registration và các compatibility endpoint cần thiết;
- customer chỉ đọc/ghi tài nguyên thuộc chính mình;
- operator có quyền đọc dữ liệu vận hành;
- admin quản lý cabinet, product, user, refill và refund;
- payment chỉ cho chủ order;
- device write yêu cầu `X-Device-Code` và `X-Device-Key` theo cabinet;
- cross-cabinet device writes bị từ chối;
- `ALLOW_LEGACY_SHARED_DEVICE_KEY=false` mặc định;
- authorization phải chạy trước idempotency lookup và trước database mutation.

## 16. Deployment hiện tại

Demo local hiện dùng SQLite tại `smart_vending_demo.db`.

Docker Compose hiện cũng cấu hình SQLite volume và Redis optional. Điều này phù hợp demo/single-node nhưng chưa phải production architecture hoàn chỉnh.

Các default không được dùng nguyên trạng ở production:

- `DEBUG=true` trong default config;
- `SECRET_KEY=development-only-change-me`;
- shared demo API key;
- SQLite single-file database;
- Redis disabled;
- chưa có TLS/reverse proxy specification;
- chưa có centralized logging/metrics/alerting;
- chưa có automated backup/restore procedure đã kiểm chứng;
- chưa có CI/CD release gate rõ ràng.

Pilot/production nên dùng PostgreSQL, secrets thật, migration deployment, backup và monitoring.

## 17. Trạng thái kiểm thử gần nhất

Kết quả kiểm tra gần nhất vào 2026-09-25:

- Backend: 172 tests passed.
- Pi gateway: 47 tests passed.
- Legacy Raspberry Pi scenario suite: 28/28 passed.
- Flutter/Dart analyzer: no issues found.
- SQLite `integrity_check`: OK.
- Foreign-key check: không có lỗi.

Các test trên xác nhận tốt application base và mock/integration flow, nhưng không thay thế được test trên tủ vật lý thật.

Các test còn cần bổ sung hoặc thực hiện:

- integrated camera + `.eim` + loadcell test trên Raspberry Pi;
- ROI/slot filtering cho AI/weight fusion;
- loadcell calibration cho từng shelf/slot;
- door sensor thật;
- five-product physical TAKE/RETURN;
- cùng lúc lấy nhiều sản phẩm;
- sản phẩm có trọng lượng gần nhau;
- Pi mất mạng và phục hồi;
- backend/Pi restart giữa session;
- power-loss recovery;
- PayOS sandbox/webhook;
- end-to-end soak test trên tủ thật.

## 18. Mức độ hoàn thành

### Đã hoàn thành hoặc đủ tốt cho software demo

- database foundation;
- backend API foundation;
- auth và authorization;
- product management;
- cabinet inventory và refill;
- inventory movements;
- shopping session;
- persistent cart;
- mock TAKE/RETURN;
- order creation;
- internal wallet payment/refund;
- Flutter customer flow;
- Flutter admin flow;
- Pi UART/HTTP gateway foundation;
- loadcell algorithm foundation;
- retry/durable queue;
- automated software tests.

### Chưa hoàn thành cho physical prototype đầy đủ

- đồng bộ catalog động từ backend xuống Pi;
- mapping shelf/slot/sensor/ROI vào Pi runtime;
- nhiều shelf/loadcell hoạt động thực tế;
- door sensor thật;
- AI camera inference;
- ROI runtime;
- AI + loadcell + slot fusion;
- nhận diện tin cậy năm sản phẩm có trọng lượng gần nhau;
- recovery của active session sau Pi restart.

### Chưa hoàn thành cho production

- PayOS/real money;
- PostgreSQL production validation;
- production secrets;
- TLS/deployment hardening;
- monitoring/alerting;
- backup/restore drill;
- CI/CD release process;
- physical end-to-end acceptance test;
- operational runbook.

Kết luận chính xác:

- Software-only/mock demo: gần hoàn chỉnh và đang chạy tốt.
- Physical prototype cho một sản phẩm/loadcell: có nền tảng để thử nghiệm.
- Physical cabinet tự động nhận diện đủ năm sản phẩm: chưa hoàn chỉnh.
- Production system: chưa hoàn chỉnh.

## 19. Dữ liệu/runtime cần lưu ý

Tại thời điểm cập nhật context:

- database có năm active products mới;
- năm `ai_class` active là `milo`, `th_milk`, `ovaltine`, `vinamilk_chocolate`, `vinamilk_less_sugar`;
- `CAB-DEMO-001` và `CAB-DEMO-002` có đủ năm sản phẩm, mặc định 10 đơn vị mỗi sản phẩm;
- fruit products cũ inactive;
- còn một session demo lịch sử bị kẹt ở trạng thái `unlocked` trên `CAB-DEMO-145616`;
- repository đang có nhiều thay đổi chưa commit, bao gồm cả file mới và file bị xóa;
- không được reset, checkout hoặc xóa các thay đổi hiện có khi chưa có yêu cầu rõ ràng.

Database backups quan trọng:

- `smart_vending_demo.before_product_swap_20260926.db`
- `smart_vending_demo.before_product_swap_20260920.db`
- `smart_vending_demo.before_fanta_to_mirinda_20260923.db`
- `smart_vending_demo.before_ai_label_sync_20260925.db`
- `smart_vending_demo.before_pocky_ai_label_fix_20260925.db`

## 20. Thứ tự phát triển tiếp theo

### P0 — Chốt baseline

1. Review toàn bộ thay đổi chưa commit.
2. Xác nhận migrations chạy được trên database sạch và bản sao dữ liệu thật.
3. Dọn session demo bị kẹt bằng luồng nghiệp vụ an toàn.
4. Commit một baseline có thể tái tạo.
5. Chốt số shelf/slot thực tế của tủ.

### P1 — Đồng bộ cabinet configuration

1. Tạo/read API cấu hình shelf/slot nếu endpoint hiện tại chưa đủ.
2. Map `sensor_channel` và `camera_roi_json` cho từng slot.
3. Cho Pi tải product catalog theo cabinet.
4. Loại bỏ việc phải sửa catalog ở nhiều source file.

### P2 — Hoàn thiện hardware events

1. Kết nối door sensor thật.
2. ESP32 phát `DOOR: open/closed` thật.
3. Bỏ synthesized door-open/lock-close fallback khi phần cứng ổn định.
4. Bật đúng số HX711/shelf thực tế.
5. Calibration và persistence offset/scale.

### P3 — Edge AI và fusion

1. Chụp dataset trong đúng tủ và bao bì thật.
2. Train/deploy và đánh giá model cho năm sản phẩm, sau đó chốt confidence threshold.
3. Deploy `.eim` lên Raspberry Pi.
4. Implement camera capture và ROI.
5. Kiểm thử và tinh chỉnh fusion hiện có; bổ sung ROI/slot và timing theo tủ thật.
6. Đẩy kết quả vào `TempCart` hiện tại; không tạo business flow mới nếu không cần.

### P4 — Thanh toán thật

1. Tích hợp PayOS sandbox.
2. Tạo payment request/link/QR.
3. Xác thực webhook.
4. Idempotent webhook processing.
5. Payment timeout/cancel/failure recovery.
6. Reconciliation và audit.

### P5 — Production hardening

1. PostgreSQL.
2. Redis nếu cần multi-instance/live cache.
3. Secrets management.
4. TLS và reverse proxy.
5. Monitoring/logging/alerts.
6. Backup/restore.
7. CI/CD và migration release gate.
8. End-to-end physical acceptance test.

## 21. Quy tắc làm việc với repository

Khi thực hiện task mới:

1. Đọc file liên quan trước khi sửa.
2. Không coi thảo luận cũ chính xác hơn source code.
3. Phân biệt rõ current implementation, problem, recommended change và future plan.
4. Không thay đổi API contract nếu chưa trace tất cả consumer.
5. Không tạo framework/service mới khi code hiện tại có thể mở rộng.
6. Không coupling Flutter với AI/camera implementation.
7. Không để Pi quyết định authoritative price.
8. Không hard-code product identity theo vị trí nếu database slot mapping có thể dùng.
9. Không dùng MQTT nếu không có yêu cầu mới.
10. Không tự động chuyển sang WebSocket.
11. Không chạy destructive database hoặc Git command.
12. Không xóa migrations hoặc dữ liệu lịch sử.
13. Không ghi đè thay đổi chưa commit của người dùng.
14. Luôn chạy test phù hợp sau khi sửa.
15. Khi thay đổi catalog, phải đồng bộ backend seed, Pi gateway, simulator, Flutter visual mapping, demo scenario và dữ liệu database.

## 22. Key files

### Backend

- `app/api/v1/api.py`
- `app/core/config.py`
- `app/core/demo_product_catalog.py`
- `app/models/product.py`
- `app/models/cabinet_inventory.py`
- `app/models/cabinet_shelf.py`
- `app/models/cabinet_slot.py`
- `app/models/session_cart.py`
- `app/services/cart_inventory_service.py`
- `app/services/session_cart_service.py`
- `app/services/shopping_session_service.py`
- `app/services/payment_service.py`
- `app/api/v1/endpoints/device_telemetry.py`
- `app/api/v1/endpoints/device_events.py`
- `app/api/v1/endpoints/sessions.py`

### Pi gateway

- `pi_gateway/session_controller.py`
- `pi_gateway/stable_weight.py`
- `pi_gateway/product_catalog.py`
- `pi_gateway/temp_cart.py`
- `pi_gateway/backend_client.py`
- `pi_gateway/durable_queue.py`
- `pi_gateway/uart_parser.py`

### ESP32

- `esp32_node/main/esp32_node.c`
- `esp32_node/components/hx711/`
- `esp32_node/components/lock/`
- `esp32_node/components/pi_uart/`

### Flutter

- `smart_vending_app/lib/app/providers.dart`
- `smart_vending_app/lib/app/router/app_router.dart`
- `smart_vending_app/lib/features/sessions/`
- `smart_vending_app/lib/features/orders/`
- `smart_vending_app/lib/features/wallet/`
- `smart_vending_app/lib/features/admin_products/`
- `smart_vending_app/lib/features/admin_refill/`
- `smart_vending_app/lib/shared/presentation/product_visuals.dart`

### Documentation

- `CURRENT_ARCHITECTURE.md`
- `docs/API_AUTHORIZATION.md`
- `docs/DATABASE_ARCHITECTURE.md`
- `docs/PRODUCT_MANAGEMENT.md`
- `docs/INVENTORY_MOVEMENTS.md`
- `docs/raspberry-pi-integration.md`
- `docs/demo-flow.md`

## 23. Definition of Done

Không được tuyên bố toàn bộ hệ thống hoàn chỉnh chỉ vì mock demo hoặc automated tests pass.

### Software demo done

- người dùng đăng nhập;
- scan QR và tạo session;
- mock/Pi gửi cart changes;
- app hiển thị cart;
- return làm giảm cart;
- finalize tạo đúng order;
- backend dùng giá từ database;
- inventory giảm đúng;
- payment ví nội bộ hoạt động;
- history hiển thị đúng;
- automated tests pass.

### Physical prototype done

- door sensor thật hoạt động;
- tất cả shelf/loadcell thực tế được calibration;
- camera và `.eim` chạy ổn định;
- ROI/slot mapping hoạt động;
- AI + weight fusion nhận diện năm sản phẩm đạt ngưỡng accuracy đã chốt;
- TAKE/RETURN nhiều kịch bản hoạt động trên tủ thật;
- offline/restart recovery được kiểm thử;
- không tạo trùng order hoặc trừ tồn kho hai lần.

### Production done

- real payment qua PayOS hoàn chỉnh;
- PostgreSQL và migration deployment được kiểm chứng;
- secrets/TLS/monitoring/backup sẵn sàng;
- security, load, recovery và physical acceptance tests đạt yêu cầu;
- có runbook vận hành và rollback;
- có release version được commit/tag, không phụ thuộc vào worktree local chưa commit.

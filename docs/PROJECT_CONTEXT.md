# MASTER PROJECT CONTEXT
# Smart Vending Machine / Smart Grab-and-Go Cabinet

> Cập nhật theo source code ngày 2026-09-28. Đây là mô tả high-level canonical
> của hệ thống. Chi tiết sensor fusion nằm tại
> [`sensor_fusion_architecture.md`](sensor_fusion_architecture.md). Khi tài liệu
> khác source code, implementation và migration hiện tại là nguồn sự thật.

## 1. Mục tiêu và ranh giới hệ thống

Hệ thống là tủ Grab-and-Go: người dùng mở tủ, lấy hoặc trả sản phẩm, đóng tủ,
nhận giỏ hàng và thanh toán. Đây không phải vending machine chọn nút rồi máy nhả
sản phẩm.

Các ranh giới đang được giữ trong implementation:

- Computer Vision chạy cục bộ trên Raspberry Pi, không chạy trên backend.
- Edge Impulse nhận diện sản phẩm nhưng một detection riêng lẻ không được sửa giỏ.
- Load cell đo thay đổi vật lý theo shelf nhưng không được dùng một mình để chọn SKU.
- Chỉ sensor fusion đã xác nhận mới tạo thay đổi thương mại.
- Backend/database quyết định product, giá, tồn kho, cart, order và payment.
- Flutter không phụ thuộc vào Edge Impulse, camera hay thuật toán fusion.
- Giao tiếp Pi/backend dùng HTTP và WebSocket cho cart push; không dùng MQTT.

## 2. Kiến trúc runtime hiện tại

```text
Logitech C270
  -> FrameGrabber
  -> LatestFrameBuffer (một frame mới nhất)
  -> Edge Impulse .eim object detection
  -> tất cả bounding boxes đạt confidence
  -> ProductMotionTracker
       track_id + label voting + ROI/gate + trajectory
  -> VisionCandidate (PICKUP hoặc RETURN)
                                        +
ESP32/HX711 -> UART -> WeightEventDetector -> WeightEvent theo shelf
                                        +
ProductCatalog + ShelfConfiguration ----+
                                        v
                              SensorFusionEngine
                              CONFIRMED | UNRESOLVED
                                        |
                              SQLite EventLedger
                                        |
                         TempCartReducer (CONFIRMED only)
                                        |
                         durable BackendClient outbox
                                        |
                 POST /api/v1/device-events
                 event_type=product_interaction
                                        |
                      backend idempotent SessionCart update
                                        |
                         WebSocket cart.updated + REST fallback
                                        |
                                  Flutter UI
```

Camera capture, inference, UART processing và HTTP delivery chạy độc lập. Không
có server-inference flow. `LatestFrameBuffer` thay frame cũ bằng frame mới nên
inference không xử lý một FIFO bị trễ.

## 3. Điều kiện tạo product interaction

### PICKUP

Tracker phải thấy `shelf -> transition -> gate -> outside`. Fusion chỉ xác nhận
khi vision có SKU ổn định, source shelf khớp, weight delta âm trên cùng shelf,
timestamp nằm trong fusion window và độ lệch khối lượng nằm trong tolerance của
SKU.

### RETURN

Tracker phải thấy `outside -> gate -> transition -> shelf`. Fusion yêu cầu weight
delta dương tương thích. Return đúng shelf có `placement_status=CORRECT`; return
sang shelf khác có `WRONG_SHELF`. Cả hai đều gỡ sản phẩm khỏi cart nếu cart đang
có sản phẩm đó, còn sai vị trí vẫn được giữ trong evidence/event.

### UNRESOLVED

Thiếu vision/weight, sai hướng, sai shelf, quá thời gian, label mơ hồ, confidence
thấp hoặc weight không tương thích đều tạo `UNRESOLVED`. Event này được lưu ở
edge ledger, tăng `uncertain_events`, không sửa cart, không gửi
`product_interaction` lên backend và chặn automatic checkout khi
`BLOCK_FINALIZE_ON_UNCERTAIN=true`.

Một interaction hiện biểu diễn đúng một sản phẩm. Multi-item simultaneous
pickup/return chưa được giải quyết thành quantity lớn hơn một.

## 4. Catalog, label và shelf hiện tại

Pi catalog và backend giữ năm SKU/AI label. Demo `CAB-DEMO-001` hiện bật
`ACTIVE_SHELVES=shelf_1,shelf_2`: shelf_1 dùng C270 USB `/dev/video0`, chứa
Milo x2/Pepsi x2; shelf_2 dùng IMX708 Wide Picamera2 camera 0, chứa Pocky x1/
Nabati x1, không còn TH Milk. Chi tiết cập nhật: [Shelf 2 inventory](shelf-2-inventory-update.md).

| SKU và AI label | Tên | Unit | Weight | Tolerance | Shelf | Demo quantity |
| --- | --- | --- | ---: | ---: | --- | ---: |
| `th_true_milk_110ml` | TH true MILK 110ml (label/catalog lịch sử) | `box` | 113 g | 10 g | Không lắp | 0 |
| `milo_180ml` | Milo 180ml | `box` | 190 g | 12 g | `shelf_1` | 2 |
| `pepsi_can_330ml` | Pepsi lon 330ml | `can` | 335 g | 20 g | `shelf_1` | 2 |
| `pocky_strawberry_38g` | Pocky dâu 38g | `box` | 48 g | 7 g | `shelf_2` | 1 |
| `nabati_cheese_50g` | Nabati Wafer phô mai 50g | `pack` | 52 g | 7 g | `shelf_2` | 1 |

Expected initial weight được tính từ quantity × calibration của SKU, không lưu
total cũ: shelf 1 hiện là `2 × 190 + 2 × 335 = 1050 g` (reference, không phải
điều kiện unlock). Baseline mỗi session so với inventory hiện tại của backend.
Hai shelf và
ROI/product zones được cấu hình trong `edge/pi_gateway/shelf_config.example.json`.
Firmware `esp32_node_1` hiện khai báo và publish hai shelf.

Các SKU fruit, soft-drink và carton demo cũ được retire/inactive để giữ lịch sử.
Chúng không phải label hợp lệ cho model hiện tại.

Nguồn catalog runtime hiện vẫn bị lặp có chủ ý:

- backend seed: `backend/app/core/demo_product_catalog.py`;
- edge catalog: `edge/pi_gateway/product_catalog.py`;
- shelf/ROI deploy config: `edge/pi_gateway/shelf_config.json`, khởi tạo từ file example.

Database là nguồn authoritative cho commerce. Pi catalog/shelf config là cấu
hình edge cần được deploy đồng bộ; Pi chưa tải catalog động từ backend.

## 5. Product và layout data

`products` lưu SKU, AI class, unit, price, unit weight và các field calibration:

- `weight_tolerance_grams`;
- `weight_mean_grams`;
- `weight_std_dev_grams`;
- `weight_min_grams`;
- `weight_max_grams`;
- `weight_sample_count`.

`cabinet_shelves` và `cabinet_slots` lưu layout nghiệp vụ, product assignment,
sensor channel, capacity và optional camera ROI. Pi hiện đọc shelf/ROI từ JSON
deploy-time thay vì gọi API để đọc các bảng này.

## 6. Session và device-event flow

Static QR là flow chính:

```text
Flutter POST /sessions/request-unlock
  -> session AUTHORIZED
  -> Pi poll GET /device/pending-unlock
  -> UART UNLOCK
  -> unlock_sent -> SHOPPING
  -> door_opened (nếu ESP32 gửi)
  -> product_interaction events trong khi shopping
  -> door_closed -> PENDING_CHECKOUT
  -> late product_interaction reconciliation vẫn được phép
  -> cart_ready -> finalize-cart
```

Các device event hiện hỗ trợ `unlock_sent`, `unlock_failed`, `door_opened`,
`door_closed`, `cart_ready`, `device_online`, `device_offline` và
`product_interaction`.

`product_interaction` chỉ hợp lệ khi session là `shopping` hoặc
`pending_checkout`. Backend chỉ cho payload `status=CONFIRMED` sửa cart. Event
phải có `event_id`, `action=PICKUP|RETURN` và `sku_id` hợp lệ trong inventory của
cabinet.

Fusion `event_id` được dùng làm `correlation_id`, durable-queue `event_id` và
thành phần của `Idempotency-Key`. Database có unique index trên
`(cabinet_id, correlation_id)`, nên retry không áp dụng interaction hai lần.

## 7. Cart, realtime và finalize

Backend xử lý một confirmed product event trong cùng transaction với device
event: kiểm tra cabinet/session/state, resolve active product và cabinet
inventory, tăng/giảm persistent `SessionCart`, lưu `device_events`, rồi commit.
Sau đó backend broadcast WebSocket `cart.updated`.

Flutter kết nối `/api/v1/ws/sessions/{session_id}/temp-cart` và nhận
`temp_cart.snapshot`, `temp_cart.updated` hoặc `cart.updated`. REST cart endpoint
vẫn là fallback/recovery path.

Legacy `POST /device-telemetry/temp-cart` vẫn tồn tại cho snapshot telemetry và
compatibility. Nó không thay đổi quy tắc rằng raw AI detection hoặc raw weight
không được trực tiếp quyết định SKU.

Sau `door_closed`, Pi chỉ finalize khi không có unresolved interaction. Pi gửi
`cart_ready`, sau đó queue `POST /sessions/{session_id}/finalize-cart`. Backend
chuẩn hóa SKU, tên và giá theo cabinet inventory, tạo cart snapshot/order, trừ
inventory, ghi movement và có thể auto-pay bằng internal wallet.

## 8. Durability và restart recovery

Edge có hai SQLite stores với vai trò khác nhau:

- `EventLedger`: source of truth cục bộ cho confirmed/unresolved fusion results;
- `DurableQueue`: outbox cho HTTP requests đến backend.

Thứ tự commit là fusion -> ledger -> reducer -> enqueue backend request. Khi
mạng lỗi, cart edge vẫn được xây từ confirmed ledger events và request còn trong
outbox. `BackendEventSync` retry queue ở background khi
`BACKGROUND_SYNC_ENABLED=true`; chế độ tắt background sync replay trong vòng
poll của controller.

Khi Pi restart, gateway hỏi `/device/current-session`. Session `shopping`,
`unlocked` và `pending_checkout` được phục hồi; confirmed ledger events rebuild
TempCart; pending confirmed entries được enqueue lại; weight detector lấy lại
baseline từ shelf readings hiện có. Recovery không biến unresolved event thành
confirmed và không bỏ qua checkout review.

## 9. Telemetry và audit

`device_telemetry_raw` lưu hardware status và raw weight telemetry. Đây là dữ
liệu quan sát/diagnostic, không phải product identity. `session_cart_snapshots`
lưu immutable cart snapshots từ telemetry/finalize. `device_events` lưu lifecycle
và confirmed product interactions.

Redis là cache tùy chọn cho latest hardware, weight, heartbeat và temp cart;
database vẫn là nguồn durable. Không có MQTT broker hoặc MQTT topic trong flow.

## 10. State và payment

Session chính đi qua `created/authorized -> unlocked/shopping ->
pending_checkout -> completed`. `unlock_sent` hiện có thể chuyển trực tiếp
`authorized -> shopping` để phù hợp hardware demo. `door_closed` chuyển từ
`shopping` hoặc `unlocked` sang `pending_checkout`; empty cart đáng tin cậy có
thể hoàn tất sớm.

Payment thành công hoàn tất order/session. Payment thất bại giữ order/session để
user top-up và retry với idempotency key mới. Payment hiện là internal wallet;
PayOS chưa được implement.

## 11. Deployment và cấu hình

Backend demo dùng SQLite; PostgreSQL là hướng pilot/production. Redis optional
và tắt mặc định. Pi cần model `.eim`, camera C270, serial port, credentials,
shelf JSON, ledger path và outbox path.

Các feature flag quan trọng gồm `AI_FUSION_ENABLED`, `AI_TRACKING_ENABLED`,
`AI_TRACKING_SHADOW_MODE`, `SENSOR_FUSION_ENABLED`,
`BACKGROUND_SYNC_ENABLED` và `BLOCK_FINALIZE_ON_UNCERTAIN`.

## 12. Trạng thái và hạn chế còn lại

Đã có trong code và automated tests:

- latest-frame camera pipeline và Edge Impulse runner;
- multi-detection motion tracker, label voting và trajectory;
- two-shelf weight event detection;
- confirmed/unresolved fusion và wrong-shelf metadata;
- persistent edge ledger và durable HTTP outbox;
- backend idempotent product-event cart mutation;
- WebSocket cart update và Flutter handling;
- restart cart/session recovery.

Vẫn cần xác nhận trên tủ thật:

- ROI theo góc C270 thực tế và `.eim` với đúng năm AI labels
  (`th_milk`, `milo`, `pepsi`, `pocky`, `nabati`) được map sang canonical SKU;
- weight distribution/tolerance cho từng SKU và shelf;
- pickup/return nhanh, occlusion và wrong-shelf return;
- đồng thời nhiều sản phẩm;
- mất mạng, process restart và power loss giữa session;
- door-close khi evidence còn pending;
- operator flow để resolve một session cần review.

## 13. Tài liệu canonical và historical

- `PROJECT_CONTEXT.md`: overview business/system hiện tại.
- `sensor_fusion_architecture.md`: chi tiết pipeline edge và vận hành.
- `AI_LOADCELL_TEST_GUIDE.md`: historical tombstone cho shortcut đã xóa.
- `EDGE_PRODUCT_EVENT_TRACKING.md`: historical design record trước refactor.

Các file implementation chính là `camera_pipeline.py`, `vision_runner.py`,
`product_motion_tracker.py`, `weight_event_detector.py`, `sensor_fusion.py`,
`event_ledger.py`, `edge_event_processor.py`, `backend_event_sync.py`,
`device_event_service.py`, `session_cart_service.py` và
`session_cart_realtime.py` trong các thư mục tương ứng.

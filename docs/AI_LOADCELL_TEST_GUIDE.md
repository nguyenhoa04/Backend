# AI + Loadcell Payment Test on Raspberry Pi

This guide matches the current demo hardware:

- backend: `http://192.168.0.105:8000`;
- Raspberry Pi UART: `/dev/ttyS0` (`/dev/serial0` points to the same device);
- camera: Logitech C270 at `/dev/video0`;
- model: `/home/tuduchiep123/models/drink-linux-aarch64-v2-impulse-#1.eim`;
- cabinet: `CAB-DEMO-001`.

## 1. Stop processes that own the camera or UART

Stop the standalone Edge Impulse runner with `Ctrl+C`. Also close miniterm before starting the gateway. Only the gateway may own the camera and UART during the integrated test.

## 2. Install Raspberry Pi dependencies

```bash
cd ~/Documents/Backend
source ~/venv/bin/activate
pip install -r pi_gateway/requirements-ai.txt
```

## 3. Configure `pi_gateway/.env`

```env
BACKEND_BASE_URL=http://192.168.0.105:8000
DEVICE_CODE=PI-CAB-DEMO-001
DEVICE_KEY=demo-key-cab-demo-001
CABINET_CODE=CAB-DEMO-001
CABINET_ID=

SERIAL_PORT=/dev/ttyS0
BAUD_RATE=115200
SERIAL_TIMEOUT_SECONDS=0.50
SERIAL_RECONNECT_DELAY_SECONDS=2.0
WEIGHT_STABILITY_RESAMPLE_SECONDS=0.25

HTTP_TIMEOUT_SECONDS=8.0
HTTP_RETRY_COUNT=2
HTTP_RETRY_DELAY_SECONDS=1.5

HARDWARE_STATUS_INTERVAL_SECONDS=5.0
WEIGHT_TELEMETRY_INTERVAL_SECONDS=2.0
TEMP_CART_PUSH_INTERVAL_SECONDS=3.0
SESSION_FINALIZE_DELAY_SECONDS=10.0
HEARTBEAT_INTERVAL_SECONDS=15.0

DIRECT_LOADCELL_CART_ENABLED=false
DIRECT_LOADCELL_EMPTY_THRESHOLD_G=30.0

STABLE_WINDOW_SIZE=3
STABLE_MAX_SPREAD_G=6.0
MIN_NOISE_DELTA_G=8.0
MIN_SIGNIFICANT_DELTA_G=25.0
MAX_DELTA_G=3000.0
DETECTION_COOLDOWN_SECONDS=0.75
MAX_MATCH_QUANTITY=1

AI_FUSION_ENABLED=true
AI_MODEL_PATH="/home/tuduchiep123/models/drink-linux-aarch64-v2-impulse-#1.eim"
AI_CAMERA_DEVICE=0
AI_CONFIDENCE_THRESHOLD=0.80
AI_STABLE_FRAMES=3
AI_OBSERVATION_TTL_SECONDS=5.0
AI_PREVIEW_ENABLED=true
AI_PREVIEW_HOST=0.0.0.0
AI_PREVIEW_PORT=8765

# Single-camera ROI/motion tracking. Leave false until ai_roi.json has been
# calibrated against the actual Edge Impulse cropped frame in the preview.
AI_TRACKING_ENABLED=false
AI_ROI_CONFIG_PATH=/home/tuduchiep123/pi_gateway/ai_roi.json
AI_TRACKING_SHADOW_MODE=true
# Optional: capture continuously and infer only the newest frame. First compare
# color/labels with the standard Edge Impulse capture path on the target Pi.
AI_LATEST_FRAME_CAPTURE_ENABLED=false

DEFAULT_CONFIDENCE=0.90
LOG_LEVEL=DEBUG
```

### Xem trực tiếp AI đang detect

Khi `AI_PREVIEW_ENABLED=true`, cả `python app.py` và
`scripts/test_ai_loadcell_live.py` đều dùng chính frame inference để mở một
trang preview. Không chạy thêm script camera khác vì `/dev/video0` chỉ nên được
một tiến trình sử dụng.

Sau khi gateway hoặc bài test in ra `AI preview ready`, mở từ máy tính/điện
thoại cùng mạng LAN:

```text
http://192.168.0.104:8765
```

Trang này hiển thị video, bounding box, label, confidence và ngưỡng chấp nhận.
Detection đạt ngưỡng có màu xanh; detection dưới ngưỡng vẫn được hiển thị màu
cam để hỗ trợ chỉnh camera và kiểm tra model. Preview không có xác thực và chỉ
nên dùng trong mạng test. Tắt bằng `AI_PREVIEW_ENABLED=false` sau khi hoàn tất.

### Hiệu chỉnh ROI và cổng cho một camera

Copy cấu hình mẫu nhưng không dùng nguyên tọa độ mẫu để thanh toán:

```bash
cd /home/tuduchiep123/pi_gateway
cp ai_roi.example.json ai_roi.json
```

Các điểm trong JSON là tọa độ chuẩn hóa `0..1` trên **cropped/model frame mà
preview đang hiển thị**, không phải mặc định là frame thô của C270. `visible_roi`
bao vùng còn nhìn thấy sản phẩm; `gate_roi` phủ dải ngay phía trên mép tủ và
được xét trước nếu hai polygon chồng nhau.

Sau khi sửa tọa độ, bật shadow observation trước:

```env
AI_TRACKING_ENABLED=true
AI_ROI_CONFIG_PATH=/home/tuduchiep123/pi_gateway/ai_roi.json
AI_TRACKING_SHADOW_MODE=true
AI_LATEST_FRAME_CAPTURE_ENABLED=false
```

Preview sẽ vẽ `ROI`, `GATE`, track ID, nhãn tổng hợp và zone. Log
`AI motion event` chỉ được tạo khi một track đi qua đúng chuỗi chuyển động.
Khi shadow mode là `true`, event chỉ được vẽ/ghi log và không được đưa vào
`AiWeightFusion`, vì vậy không thể cập nhật giỏ. Sau khi video test đạt yêu cầu,
đặt `AI_TRACKING_SHADOW_MODE=false`; lúc đó fusion vẫn yêu cầu delta loadcell
cùng hướng và khối lượng phù hợp. Output model phải có `bounding_boxes`; output chỉ có
`classification` không đủ thông tin để theo dõi chuyển động.

Khi luồng chuẩn đã ổn, có thể thử newest-frame mode:

```env
AI_LATEST_FRAME_CAPTURE_ENABLED=true
```

So sánh label/màu ảnh và log trên Pi trước/sau khi bật. Nếu OpenCV và Edge
Impulse cho màu đầu vào khác nhau trên driver hiện tại, giữ `false` cho tới khi
chuẩn hóa màu; logic tracker vẫn hoạt động với capture mặc định.

Với cấu hình trên, Pi cần khoảng `3 x 0.25s = 0.75s` để xác nhận một
plateau cân ổn định. Không nên giảm tiếp trước khi kiểm tra nhiễu thực tế của
loadcell.

App nhận thay đổi giỏ qua WebSocket đã xác thực tại:

```text
ws://<backend>/api/v1/ws/sessions/<session_id>/temp-cart
```

Ngay sau khi kết nối, app gửi access token trong message đầu tiên (không đặt
token trên URL). Màn hình Active Session vẫn gọi REST mỗi 15 giây làm fallback
nếu WebSocket mất kết nối; polling không còn nằm trên đường cập nhật chính.

## 4. Preflight checks

```bash
curl -sS http://192.168.0.105:8000/health
ls -l /dev/ttyS0 /dev/video0
test -f "/home/tuduchiep123/models/drink-linux-aarch64-v2-impulse-#1.eim" && echo MODEL_OK
```

Expected backend response:

```json
{"status":"healthy"}
```

## 5. Start the integrated gateway

```bash
cd ~/Documents/Backend/pi_gateway
source ~/venv/bin/activate
python app.py
```

Expected startup messages include:

```text
Starting Edge Impulse vision
Edge Impulse ready
ESP32 serial connected on /dev/ttyS0 @ 115200 baud
```

## 6. Test one Ovaltine pickup

1. Put one Ovaltine on the active shelf and wait until the UART weight is stable.
2. Keep the whole product visible to the camera for at least one second.
3. Start a shopping session for `CAB-DEMO-001` from the Flutter app.
4. After unlock, wait for the camera to log a stable `ovaltine` observation.
5. Lift exactly one Ovaltine. Do not touch the shelf for about three seconds.
6. Confirm the temporary cart shows one Ovaltine.
7. Let the session finalize, then pay the generated order with the demo wallet.

Expected fusion log:

```text
AI stable | label=ovaltine | confidence=...
Weight detection | ... direction=pickup ... delta_g=-...
AI/weight fusion accepted | direction=pickup | label=ovaltine | sku=ovaltine ... quantity=1
TEMP CART add | Ovaltine x1 | qty=1
```

If the AI label and weight do not agree, the event is marked uncertain and nothing is charged.

## 7. Return test

During an active session, put the same product back on the shelf. The expected direction is `put_back`, and the item must be removed from the temporary cart exactly once.

## 8. Test all five products before the integrated app flow

Stop `python app.py` because the diagnostic needs exclusive access to the UART
and camera, then run:

```bash
cd /home/tuduchiep123/pi_gateway
source /home/tuduchiep123/venv/bin/activate
python scripts/test_ai_loadcell_live.py --all
```

The script tests these mappings in order:

```text
milo                  -> milo
th_milk               -> th_milk
ovaltine               -> ovaltine
vinamilk_chocolate     -> vinamilk_chocolate
vinamilk_less_sugar    -> vinamilk_less_sugar
```

For each prompt:

1. Leave only the requested product on shelf 1.
2. Show the complete product to the camera and press Enter.
3. Wait for `BASELINE_READY`, then lift the product.
4. Wait for `PASS_PICKUP`, show the same product to the camera, and put it back.
5. Do not replace it with the next product until `PRODUCT_TEST_PASSED` and the
   next prompt appear. Processing is paused at that prompt, so swapping products
   cannot create a false cart event.

The final success marker is:

```text
ALL_PRODUCTS_TEST_PASSED
```

To rerun only one failed SKU:

```bash
python scripts/test_ai_loadcell_live.py --sku milo
python scripts/test_ai_loadcell_live.py --sku th_milk
python scripts/test_ai_loadcell_live.py --sku ovaltine
python scripts/test_ai_loadcell_live.py --sku vinamilk_chocolate
python scripts/test_ai_loadcell_live.py --sku vinamilk_less_sugar
```

## Known test limitations

- ROI/motion tracking is opt-in and its example coordinates are illustrative;
  they must be calibrated on the mounted camera.
- The current tracker handles one camera and filters detections by ROI/GATE. It
  does not infer shelf/slot identity from pixels; the configured primary
  loadcell remains authoritative for weight.
- The ESP32 firmware emits physical MC-38 door events. Relay re-lock is not a
  substitute for `DOOR: closed`.
- The deployed `.eim` must expose the five labels listed above; the former six-label model is incompatible with this catalog.
- Payment in this test uses the demo wallet flow, not a real PayOS transaction.

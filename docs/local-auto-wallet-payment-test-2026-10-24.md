# Tự thanh toán ví sau đóng cửa — local demo, 24/10/2026

## Đã xác minh và thay đổi

Nhánh Mac: `feat/wallet-balance-guard-realtime`; repository `/Users/thanhhoa/Documents/Backend`.

Không có Backend lắng nghe cổng 18000 tại thời điểm kiểm tra. Không thể đọc biến môi trường của tiến trình demo đã dừng để khẳng định terminal đó đã source file nào. Tuy nhiên, xác định được database của demo gần nhất qua giao dịch thực tế:

- DB: `/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db`, revision `20261019_0020`.
- Phiên: `SES-3FB7A80F0B16`, ngày 24/10; đơn `54082e84-d7f2-47a5-93f8-9586b177d3e5`, 12.000đ.
- Finalization lưu `PAYMENT_REQUIRED`; giao dịch sau đó ghi `Payment from customer app`, idempotency key bắt đầu `order-payment-`. Đơn đã paid, phiên completed. Giữ nguyên tất cả bản ghi này.
- DB Academic Demo 0021 `grab-and-go-academic-demo-hbm7x02x/runtime.db` chưa có hoạt động demo mới hoặc demo acknowledgement; không tự chuyển sang DB đó.

Đã đổi đúng một dòng trong `/private/tmp/grab-and-go-registration-e2e-20261021/preview.env`:

```dotenv
AUTO_PAY_ON_FINALIZE=true
```

Backup profile: `/private/tmp/auto-wallet-payment-activation-tbk1xxbh/preview.env.before`. Không sửa `.env` gốc, code nghiệp vụ, database hoặc cấu hình Pi. Đây là profile rõ ràng cho lần khởi động tiếp theo, thay cho việc suy đoán các biến của terminal cũ.

Giữ nguyên:

```dotenv
DATABASE_URL=sqlite:////private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
AUTO_CREATE_TABLES=false
DEBT_SETTLEMENT_ENABLED=false
MIN_WALLET_BALANCE_TO_UNLOCK=10000
DEBT_PROCESSING_JOB_ENABLED=false
REGISTRATION_CONSENT_ENABLED=false
REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=true
```

## Giới hạn công nợ cần biết

Profile hiện tại kiểm thử **thanh toán toàn bộ tự động khi ví đủ số dư**. DB này có 0 purchase terms documents, 0 purchase consent evidence, 0 account documents/consent events. Không bật công nợ khi thiếu điều kiện chấp thuận; không coi tương tác draft-preview là consent thật.

Logic partial settlement, trả nợ khi nạp ví và mức mở tủ 10.000đ được giữ nguyên và đã kiểm thử trong DB test biệt lập. Ca 50.000đ / đơn 65.000đ -> trừ 50.000đ, nợ 15.000đ chỉ hoạt động khi `DEBT_SETTLEMENT_ENABLED=true` và có xác nhận hiện hành hợp lệ. Bật cờ công nợ trong profile preview này hiện sẽ gặp `terms_acceptance_required`.

Nếu muốn thử công nợ theo Academic Demo, cần một bước riêng chuyển sang môi trường đã đánh dấu demo revision 0021 và để người dùng tự đọc/xác nhận tài liệu demo; xem `academic-demo-local-registration.md`. Không gán marker demo cho DB 0020, không migrate hoặc tạo consent tự động trong nhiệm vụ này.

## 1. Khởi động Backend trên Mac

Nếu có Backend cũ, dừng bằng Ctrl+C trong đúng terminal. Không chạy hai Backend khác database/cấu hình trên các cổng khác nhau rồi để app và Pi kết nối nhầm.

```bash
cd /Users/thanhhoa/Documents/Backend/backend

# Tránh kế thừa chế độ Academic Demo từ terminal dùng DB khác.
unset ACADEMIC_DEMO_MODE ACADEMIC_DEMO_INSTANCE_ID RUNTIME_ENVIRONMENT
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/preview.env
set +a

../.venv/bin/python - <<'PY'
from app.core.config import settings
assert settings.DATABASE_URL == 'sqlite:////private/tmp/grab-and-go-registration-e2e-20261021/runtime.db'
assert settings.AUTO_PAY_ON_FINALIZE is True
assert settings.DEBT_SETTLEMENT_ENABLED is False
assert settings.MIN_WALLET_BALANCE_TO_UNLOCK == 10000
assert settings.AUTO_CREATE_TABLES is False
assert settings.DEBT_PROCESSING_JOB_ENABLED is False
assert settings.ACADEMIC_DEMO_MODE is False
print('DB:', settings.DATABASE_URL)
print('AUTO_PAY_ON_FINALIZE:', settings.AUTO_PAY_ON_FINALIZE)
print('DEBT_SETTLEMENT_ENABLED:', settings.DEBT_SETTLEMENT_ENABLED)
print('MIN_WALLET_BALANCE_TO_UNLOCK:', settings.MIN_WALLET_BALANCE_TO_UNLOCK)
PY

../.venv/bin/python -m uvicorn main:app \
  --host 0.0.0.0 --port 18000 --workers 1
```

Đây là các lệnh để người dùng chạy; chưa khởi động Backend hoặc cho Pi gửi giao dịch trong quá trình chuẩn bị. Không chạy migration. Tránh lệnh cũ có inline `AUTO_PAY_ON_FINALIZE=false`; Settings được cache theo process, thay file env cần restart.

Mac Wi-Fi IP đo lúc chuẩn bị: **192.168.0.103**. Kiểm tra lại trước khi dùng, IP có thể đổi:

```bash
ipconfig getifaddr en0
curl -fsS http://127.0.0.1:18000/health
```

## 2. Raspberry Pi Gateway

Chỉ người dùng chạy bước này khi sẵn sàng cho thử nghiệm vật lý. Chưa SSH, thay file, khởi động Gateway, gửi UNLOCK, TARE/CALIBRATE hoặc flash từ phía trợ lý.

Trên Pi, dừng Gateway đang chạy bằng Ctrl+C trong terminal của Gateway; nếu do service quản lý thì dùng đúng tên service đã cấu hình, không chạy thêm bản thứ hai.

```bash
cd ~/smart-vending-v2
git status --short

# Chỉ đọc để đối chiếu mã Gateway với Mac.
sha256sum edge/pi_gateway/backend_client.py \
  edge/pi_gateway/session_controller.py edge/pi_gateway/checkout.py

cp -p edge/pi_gateway/.env \
  "edge/pi_gateway/.env.before-auto-pay-$(date +%Y%m%d-%H%M%S)"
nano edge/pi_gateway/.env
```

Trong nano, sửa duy nhất URL nếu cần:

```dotenv
BACKEND_BASE_URL=http://192.168.0.103:18000
```

URL này không có `/api/v1` vì Gateway tự thêm prefix. Giữ `DEVICE_CODE`, `DEVICE_KEY`, `CABINET_CODE`, camera, calibration, ledger và queue paths. Không thay đổi/xóa database Gateway. Lưu bằng Ctrl+O, Enter, thoát Ctrl+X.

```bash
grep '^BACKEND_BASE_URL=' edge/pi_gateway/.env
curl -fsS http://192.168.0.103:18000/health
bash scripts/run_pi_gateway.sh
```

Nếu IP Mac đã đổi, dùng IP mới ở cả file và curl. Health chỉ kiểm tra kết nối, chưa chứng minh device authentication hoặc camera/cân sẵn sàng.

SHA-256 mã Mac đã đối chiếu với tests:

| File | SHA-256 |
|---|---|
| backend_client.py | 69318459a31a984ba0dc2c0cca80678f69c7cedefd290a1334d9e518b351d7cd |
| session_controller.py | 2ee205885a478d5e2176a4a83259e2f3170c3f69a2e3d3b6b4768277b30a414b |
| checkout.py | dd4243e089d3b2964713613c56e6ac47b5166cd01bcaf2be0f19afc4cccf1415 |

Nếu khác, cần đối chiếu phiên bản thực tế trước khi khẳng định Pi tương thích. Không tự pull/merge hoặc ghi đè thay đổi của Pi. Mã Mac hiện xử lý ACK `COMPLETED`, kể cả `SETTLED_WITH_DEBT`; legacy `/finalize-cart` cũng gọi auto-pay ở Backend.

## 3. Flutter

Trên Mac, để chạy điện thoại thật cùng Wi-Fi:

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter devices
flutter run -d '<DEVICE_ID>' \
  --dart-define=BASE_URL=http://192.168.0.103:18000
```

Thay DEVICE_ID bằng ID hiện trong `flutter devices`. Dùng `flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000` nếu thử app trên chính Mac.

Backend URL được lưu trong app có thể ưu tiên hơn dart-define. Kiểm tra mục cấu hình Backend trong màn đăng nhập để chắc chắn app dùng đúng `http://192.168.0.103:18000`; điện thoại không dùng localhost. Giữ các quyền Local Network và camera cần thiết đã có.

## 4. Ca thử vật lý do người dùng thực hiện

1. Dùng **phiên QR mới**. Ví hiện tại phải đủ tiền cho sản phẩm chọn và đạt minimum mở tủ 10.000đ; không có unpaid order, công nợ hoặc active session đang chặn. Không sửa số dư bằng SQL.
2. Có thể thử một hộp Milo 12.000đ với ví >=12.000đ; ghi lại số dư trước thử. Giá hiện tại: Pepsi 15.000, Milo 12.000, Nabati 10.000, Pocky 30.000.
3. Quét QR, đợi unlock và mở cửa trong cửa sổ firmware 15 giây. ESP32 cần thấy `waiting_for_open -> active`; không mở tủ ngoài phiên được cấp quyền.
4. Lấy sản phẩm, xác nhận giỏ hàng cập nhật, đóng cửa. Đợi khóa và cân/AI đối soát cuối.
5. **Không mở hóa đơn và không bấm Thanh toán bằng ví** trước khi quan sát kết quả tự động. Dùng luồng QR vật lý, không dùng nút checkout mô phỏng của `DemoProvider` vốn còn gửi một POST payment riêng sau finalize.
6. Backend ordered flow phải nhận `POST /api/v1/sessions/<id>/session-final`, sau đó có `PAYMENT_PROCESSING`, `SESSION_COMPLETED`, `SESSION_FINAL_ACK ... state=COMPLETED`. Kết quả đủ ví: `payment_status=paid`, `settlement_state=FULLY_PAID`; số dư giảm đúng tổng giỏ.
7. Không có `POST /api/v1/payments/orders/<id>/pay` từ thao tác Flutter trong ca thử này. Giao dịch ordered auto-pay dùng key `session-payment:<session_id>`; legacy dùng `auto-pay-<order_id>`, mô tả `Auto payment for order ...`.
8. Sau khi xác nhận kết quả có thể mở hóa đơn/lịch sử chỉ để xem. Không phát lại đơn cũ hoặc sửa trạng thái bằng SQL.

## Những gì có thể chặn tự thanh toán

- `FINAL_WEIGHT_SNAPSHOT skipped: no confirmed physical close boundary`, `WEIGHT_TIMEOUT`, `LOCK_UNKNOWN`, cart/sequence mismatch hoặc `REVIEW_REQUIRED`: cần xử lý bằng chứng vật lý; bật AUTO_PAY không bỏ qua các guard này.
- Ledger/outbox khác database, pending final hoặc checkout cũ trên Pi có thể giữ gate `SESSION_NOT_READY`. Không xóa ledger/queue, không giả ACK COMPLETED.
- Thiếu ví, ví bị khóa, tiền không đủ (với DEBT OFF), sản phẩm/tồn kho không hợp lệ hoặc device authentication sai.
- AUTO_PAY chỉ chạy khi nhận finalize hợp lệ; không có scheduler tự quét và trả tất cả đơn unpaid khi khởi động.
- Nhánh retry ordered `PAYMENT_REQUIRED/PAYMENT_FAILED` hiện yêu cầu cả AUTO_PAY và DEBT enabled. Bật AUTO_PAY sau một final đã lưu với DEBT OFF không tự làm đơn cũ được trả. Không sửa nhánh recovery này trong nhiệm vụ cấu hình.
- Nút thanh toán thủ công và finalize tự động dùng khóa/idempotency/unique purchase để chống trừ trùng. Flutter DemoProvider còn gọi pay sau finalize một cách vô điều kiện, có thể nhận `already paid` nếu thử bằng luồng demo đó; không phải luồng QR vật lý đang kiểm tra.

## Kiểm thử và bảo toàn

Đã chạy:

- Backend: `test_session_finalization.py`, `test_partial_payment_activation.py`, `test_partial_settlement.py`, `test_settlement_pi_compatibility.py`, `test_local_price_policy.py`, `test_academic_demo.py`: **129 passed / 5 skipped**. Có ca tự trừ ví chỉ bằng SESSION_FINAL, duplicate/concurrency, review guards, recovery, partial/zero-wallet và Pi ACK trên DB test.
- Flutter: `session_lifecycle_test.dart`, `partial_payment_receipt_test.dart`, `debt_management_test.dart`: **33 passed**. Có cập nhật trạng thái/balance từ Backend và chống gọi full payment với đơn có debt.
- Các test dùng SQLite/fixtures biệt lập; không chạy thanh toán trên DB demo đang chuẩn bị. Không kiểm chứng phần cứng thật hoặc mã đang cài trên Pi.

Evidence và backup profile: `/private/tmp/auto-wallet-payment-activation-tbk1xxbh/`. Không thay đổi existing orders, balances, debts, session hoặc consent evidence. Không commit/push/merge.

## Rollback cờ

Dừng Backend trước. Chỉ đổi AUTO_PAY lại false, giữ các cấu hình khác:

```bash
python3 - <<'PY'
from pathlib import Path
p = Path('/private/tmp/grab-and-go-registration-e2e-20261021/preview.env')
s = p.read_text()
assert s.splitlines().count('AUTO_PAY_ON_FINALIZE=true') == 1
p.write_text(s.replace('AUTO_PAY_ON_FINALIZE=true', 'AUTO_PAY_ON_FINALIZE=false'))
PY
```

Sau đó source lại profile và restart. Đổi cờ không hoàn tiền hoặc sửa lịch sử các giao dịch đã hoàn tất; không restore database cũ để che mất giao dịch thử nghiệm.

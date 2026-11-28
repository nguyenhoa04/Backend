# Đăng ký Academic Demo cục bộ — 22/10/2026

Chỉ dùng ví ảo và công nợ mô phỏng; không nạp, thu, trả tiền thật hoặc tạo nghĩa vụ tài chính có thể cưỡng chế từ số liệu mô phỏng. Không vận hành phần cứng bằng hướng dẫn này.

## Hai luồng tách biệt

- Mặc định `ACADEMIC_DEMO_MODE=false`, `RUNTIME_ENVIRONMENT=production`: giữ nguyên registry, phê duyệt, HTTPS, SHA-256 và consent chính thức. Xem `registration-legal-local-recovery.md` cho quy trình xuất bản chính thức.
- Academic Demo: bắt buộc `ACADEMIC_DEMO_MODE=true`, `RUNTIME_ENVIRONMENT=local_academic`, SQLite tại `/private/tmp/grab-and-go-academic-demo-*/runtime.db`, mã instance khớp bản ghi đánh dấu database. Không dùng DEBUG để suy luận môi trường. Không dùng Postgres, database gốc, đường dẫn tương đối, symlink/hardlink hoặc database có tài liệu/consent chính thức.
- Backend kiểm tra khi khởi động và khi xác nhận/đánh giá điều kiện mua hàng demo. Database đã đánh dấu demo không được chạy lại như database chính thức bằng cách tắt cờ. Không coi đây là cơ chế chống quản trị viên cố ý sửa database hoặc cấu hình triển khai.
- `AUTO_CREATE_TABLES=false`, `DEBT_PROCESSING_JOB_ENABLED=false`, minimum `10000`; cờ consent chính thức và draft-preview phải OFF trong demo. `DEBT_SETTLEMENT_ENABLED` và `AUTO_PAY_ON_FINALIZE` **vẫn OFF trong profile đăng ký được tạo**, không tự kích hoạt thanh toán.

## Database đã chuẩn bị

Nguồn chỉ đọc: `/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db` (0020).

Bản sao mới: `/private/tmp/grab-and-go-academic-demo-hbm7x02x/runtime.db` (0021).

Backup nguồn trong thư mục demo: `source-backup.db`, quyền 0400. Profile: `academic-demo.env`, quyền 0600; thư mục quyền 0700. Không sửa `.env` của repository.

Migration 0021 chỉ thêm `academic_demo_environment` và `academic_demo_acknowledgements`; không seed tài liệu, phê duyệt hoặc xác nhận người dùng. CLI so sánh toàn bộ nội dung 35 bảng cũ trước/sau migration, kiểm tra integrity/FK rồi mới đánh dấu bản sao. Nguồn và `backend/smart_vending_demo.db` không thay đổi.

Giá đã kiểm tra ở bản sao: Pepsi 15.000đ, Milo 12.000đ, Nabati 10.000đ, Pocky 30.000đ, TH milk 12.000đ (giữ nguyên). Tồn kho, số dư, session và giá lịch sử được giữ nguyên.

Nếu muốn tạo một bản sao mới khác, chạy từ repository; lệnh chỉ nhận nguồn đã ở 0020/0021, không có tài liệu/consent chính thức và chưa đánh dấu demo:

```bash
cd /Users/thanhhoa/Documents/Backend
PYTHONPATH=backend .venv/bin/python -m app.cli.academic_demo \
  --source /private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
```

CLI in đường dẫn profile mới. Thay đường dẫn ở các lệnh tiếp theo nếu dùng bản sao khác. Không chạy `alembic upgrade` trực tiếp vào database gốc.

## Bật đăng ký demo trên cổng 18000

Nếu cổng 18000 đang có Backend cũ, nhấn Ctrl+C **trong terminal chạy Backend đó** trước. Không tự kill tiến trình không xác định. Chưa có thao tác chuyển Backend đang chạy sang database mới.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-academic-demo-hbm7x02x/academic-demo.env
set +a
../.venv/bin/python -m uvicorn main:app \
  --host 0.0.0.0 --port 18000 --workers 1
```

Profile đặt rõ cả ba cờ demo/instance/môi trường; nguồn database phải trùng file SQLite thực tế. Startup thất bại nếu các điều kiện cách ly không đúng, không fallback sang luồng chính thức hoặc database mặc định.

Terminal khác:

```bash
curl -fsS http://127.0.0.1:18000/health
curl -fsS http://127.0.0.1:18000/api/v1/account-terms/registration \
  | /Users/thanhhoa/Documents/Backend/.venv/bin/python -c 'import json,sys; d=json.load(sys.stdin); print(d["mode"], d["legal_consent"], d["instance_id"]); print([(p,x["version"],x["status"],x["document_sha256"]) for p,x in d["documents"].items()])'
curl -fsS http://127.0.0.1:18000/api/v1/terms/current \
  | /Users/thanhhoa/Documents/Backend/.venv/bin/python -m json.tool
```

Kỳ vọng `mode=demo`, `legal_consent=false`, tất cả tài liệu `DRAFT`, `approved_document=null`, minimum 10.000đ trong profile. Không cần external hosting hoặc approval giả. `/terms/acceptance` vẫn trả `accepted=false`, `acceptance=null`; trạng thái mô phỏng nằm riêng trong `demo_acknowledged`.

## Chạy Flutter và tự xác nhận

Trên Mac:

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
```

Trên điện thoại cùng Wi-Fi:

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter devices
DEMO_BACKEND_IP="$(ipconfig getifaddr en0)"
echo "$DEMO_BACKEND_IP"
flutter run -d '<device-id>' \
  --dart-define="BASE_URL=http://${DEMO_BACKEND_IP}:18000"
```

Nếu en0 không phải Wi-Fi đang hoạt động, chọn đúng giao diện mạng; không dùng IP cũ. Backend URL đã lưu trong app có thể ưu tiên hơn `dart-define`: kiểm tra/sửa trong mục cấu hình Backend của màn hình đăng nhập. Trên điện thoại, không dùng localhost; cho phép Local Network trên iOS khi được hỏi.

1. Mở đăng ký. Giữ thiết kế navy/mint, năm dòng tóm tắt và bốn lựa chọn riêng.
2. Mở Điều khoản đầy đủ, đọc, đóng trình xem rồi tự chọn ô Điều khoản.
3. Mở Chính sách dữ liệu, đọc, đóng rồi tự chọn ô chính sách. Xác nhận đã đọc không phải đồng ý mọi mục đích xử lý dữ liệu.
4. Mở **Thỏa thuận thử nghiệm — Ví ảo và công nợ mô phỏng**, đọc, đóng rồi tự chọn ô thỏa thuận riêng. Nút và link trong nhãn đều mở đúng nội dung đã kiểm tra hash; mở tài liệu không tự chọn ô.
5. AI Research Consent để trống theo mặc định. Trong demo, việc chọn chỉ lưu *sở thích demo*, không phải cho phép sử dụng dữ liệu cá nhân cho nghiên cứu thực tế. Không chặn đăng ký.
6. Điền họ tên >=2 ký tự, email hợp lệ/chưa trùng, mật khẩu 8–128 ký tự; số điện thoại không bắt buộc. Nhấn Tạo tài khoản sau khi cả ba xác nhận bắt buộc đã chọn. Đăng xuất/đăng nhập lại bằng tài khoản vừa tạo.
7. Người có tài khoản cũ có thể mở màn hình Mua hàng & công nợ để đọc và tự xác nhận bộ demo; không tự tạo xác nhận cho tài khoản cũ.

Payload demo chỉ có `demo_acknowledgements` (instance, version/hash và confirmed cho terms/privacy/purchase; research_optional riêng). Không gửi `account_consents`, `terms_version` hoặc `displayed_content_hash` như proof chính thức. Client không thể bật demo cho server chính thức bằng payload hoặc header.

Lịch sử demo: `GET /api/v1/academic-demo/acknowledgements` có bearer token của chính tài khoản. Xác nhận bổ sung: POST cùng route với payload demo hiện hành. Rút sở thích nghiên cứu demo: `POST /api/v1/academic-demo/research/withdraw`, idempotent và giữ lịch sử. Các API `/account-terms/history` và `/terms/history` không trộn bản ghi demo.

## Nguồn tài liệu và tính toàn vẹn

Đọc đúng bốn bản trình duyệt có sẵn tại `docs/legal/review-2026-10-21/academic-demo-2026-10-22/`, không sửa nội dung:

| Mục | Version | SHA-256 |
|---|---|---|
| Điều khoản | terms-1.1-academic-demo-review-20261022 | bc32a3a18b4c232e514a6b9a29e8b5c45120b206e2a71094d7ecff06a2b24ad7 |
| Tóm tắt | terms-1.1-academic-demo-review-20261022 | 2ebc9829565de23dfae937c1982a8be639ffb0c19064c73b385344ef2249303e |
| Chính sách dữ liệu | privacy-1.0-academic-demo-review-20261022 | 42653cd163bb7ce364396a4057f46c784e28823c3b625e5986a0f7b2f3d64edd |
| Thỏa thuận mô phỏng | purchase-debt-1.0-academic-demo-review-20261022 | 15d33858f8ac9b80a52ddfe9fe5940c182f4d08bedd4d37d618cc7649645eb69 |

Backend pin cả manifest lẫn hash nội dung; Flutter tính lại SHA-256 trước hiển thị/gửi xác nhận. Mất/sai byte, version hoặc instance => không đăng ký; đổi bộ tài liệu => xác nhận demo cũ không đáp ứng phiên bản mới. Các bản v1.0/v1.1 gốc và registry chính thức được giữ nguyên.

Các chỗ thông tin vận hành chưa xác nhận vẫn để nguyên trong dự thảo: danh tính/liên hệ, thời hạn lưu giữ, hosting, camera/cấu hình thực tế và TLS. Demo không biến các thông tin đó thành đã được xác minh, không thay thế phê duyệt cho xử lý dữ liệu cá nhân/nghiên cứu thực tế hoặc công bố chính thức. Chỉ dùng tài khoản/dữ liệu thử nghiệm thích hợp trong môi trường này.

## Kiểm thử có thể chạy lại

```bash
cd /Users/thanhhoa/Documents/Backend
PYTHONPATH=backend:edge/pi_gateway:. \
DATABASE_URL=sqlite:////private/tmp/academic-demo-tests-only.db \
ACADEMIC_DEMO_MODE=false AUTO_CREATE_TABLES=false \
DEBT_SETTLEMENT_ENABLED=false DEBT_PROCESSING_JOB_ENABLED=false \
REGISTRATION_CONSENT_ENABLED=false REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=false \
.venv/bin/python -m pytest backend/tests -q

.venv/bin/python scripts/test_academic_demo_flutter_http.py

cd mobile
flutter analyze
flutter test test/academic_demo_registration_test.dart \
  test/registration_consent_restoration_test.dart \
  test/registration_validation_widget_test.dart test/terms_integrity_test.dart
flutter test
cd ..
git diff --check
```

Không chạy tests với profile demo runtime đã source trong shell; mở terminal sạch hoặc bỏ ba biến `ACADEMIC_DEMO_MODE`, `RUNTIME_ENVIRONMENT`, `ACADEMIC_DEMO_INSTANCE_ID` trước. Test runner HTTP tự tạo DB mới, migrate toàn bộ tới 0021 và chỉ dùng cổng loopback tạm, không phải 18000. Endpoint `_test` chỉ tồn tại trong runner, không có trong app vận hành.

Kiểm thử mô phỏng xác nhận: 50.000 → đơn 65.000 → trừ 50.000 → nợ 15.000 → completed; retry không trừ/tạo nợ trùng; nạp 25.000 → trả nợ 15.000 → ví 10.000 → đủ điều kiện mở tủ nếu các guard khác hợp lệ. `REVIEW_REQUIRED` không trừ ví/ghi nợ. Tất cả trong DB test, không phải phần cứng thật. Logic tính toán, inventory và xác minh SESSION_FINAL không bị thay đổi.

## Dừng/rollback

Ctrl+C Backend demo, giữ nguyên database và lịch sử demo. Không downgrade hoặc xóa bảng xác nhận. Muốn quay về preview cũ, mở terminal sạch và dùng lại profile cũ:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/preview.env
set +a
export ACADEMIC_DEMO_MODE=false
export RUNTIME_ENVIRONMENT=production
unset ACADEMIC_DEMO_INSTANCE_ID
../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 18000 --workers 1
```

Database nguồn không bị migrate nên không cần khôi phục dữ liệu. Không nhập các xác nhận demo vào consent chính thức. Không bật cờ debt/payment hay vận hành Pi/ESP32 trong bước đăng ký này; đó là bước thử nghiệm riêng cần kiểm tra phạm vi và được cho phép tương ứng.

# Sửa lỗi đăng ký Flutter và kiểm tra consent — 22/10/2026

Repository `/Users/thanhhoa/Documents/Backend`, nhánh
`feat/wallet-balance-guard-realtime`. Không commit/push, không bật debt/auto-pay,
không vận hành phần cứng hoặc sửa database runtime/production.

## 1. Kết quả kiểm tra Backend thực trên cổng 18000

Tiến trình PID 80665 có cwd `Backend/backend`, mở đúng database
`/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db`.
Đã đọc schema OpenAPI và response API thực; không thay tiến trình hoặc cấu hình.

| Mục | Giá trị quan sát |
| --- | --- |
| Alembic | `20261019_0020` |
| Account API | `mode=draft`, generation 0, Terms/summary `1.1-draft`, Privacy `1.0-draft`, SHA-256 đúng manifest gốc |
| Purchase API | `approved_document=null`, generation 0, URL/hash null |
| Purchase version dự phòng | `2026-10-v1`, không phải tài liệu đã được phê duyệt |
| Consent bắt buộc cho purchase / debt enabled | false / false |
| Runtime trước/sau kiểm thử | 9 users; 0 account documents/events và 0 purchase documents/evidence |

Vì chưa có approved purchase document và nội dung HTTPS được xác minh, checkbox
purchase/debt bị khóa đúng thiết kế. Không có lỗi đường dẫn hoặc SHA-256 cần
vượt qua để bật checkbox. Trong preview hiện tại, thiếu purchase agreement không
chặn đăng ký tài khoản khi server chưa yêu cầu nó; hai ô tài khoản vẫn phải được
chọn để thử giao diện, nhưng không gửi legal evidence từ DRAFT.

## 2. HTTP 422 và giới hạn kết luận

Chưa có JSON lỗi/payload của lần nhập lịch sử do người dùng báo, nên không thể
khẳng định chính trường nào trong **lần nhập đó** sai. Đã hỏi phần `loc/type/msg/ctx`
không kèm input/password/token. Không suy đoán đó là lỗi thiếu consent.

Đã gửi một request chẩn đoán **cố ý không hợp lệ**, không thể tạo tài khoản vì
Pydantic chặn trước service. Response thực là 422, `error.code=validation_error`,
`error.details` là **List**, chứa đúng các lỗi sau của request chẩn đoán:

| loc | type | Ràng buộc từ Backend thực |
| --- | --- | --- |
| `body.email` | `value_error` | Email hợp lệ theo EmailStr |
| `body.full_name` | `string_too_short` | 2–255 ký tự |
| `body.phone_number` | `string_too_long` | Không bắt buộc, tối đa 20 ký tự |
| `body.password` | `string_too_short` | 8–128 ký tự |

Trước sửa, Flutter chỉ nhận `error.details` dạng Map nên bỏ mất List của Backend
và hiển thị nguyên thông báo chung tiếng Anh “Request validation failed.”.
Form chỉ kiểm tra tên không rỗng, email có `@`, mật khẩu ít nhất 8 ký tự; không
kiểm tra tên tối thiểu 2, các giới hạn tối đa hoặc độ dài password theo Unicode
code points. Vì vậy dữ liệu được form chấp nhận vẫn có thể bị Backend trả 422.

Payload của AuthRepository đã dùng đúng tên trường:
`email`, `full_name`, `password`, optional `phone_number`, optional
`account_consents`, và purchase proof riêng `terms_version`/
`displayed_content_hash`. Không đổi API hoặc bỏ trường consent để sửa lỗi.
Preview bỏ legal proof; effective mode gửi generation >0 và version/hash/confirmed
độc lập cho Terms, Privacy, research nếu tự opt-in. Purchase không nhập chung vào
account_consents. Sai/unapproved consent tiếp tục bị Backend từ chối.

## 3. Thay đổi

- `mobile/lib/core/errors/api_error_parser.dart`: đọc cả envelope hiện tại lẫn
  legacy `detail` List; dịch lỗi theo field sang tiếng Việt; giữ loc/type và ràng
  buộc độ dài trong `details.validation_errors`, không giữ input/password. Dịch
  lỗi login 401, duplicate registration và các lỗi consent/document liên quan;
  giữ nguyên status/error code và cơ chế chặn. Bản dịch 422 giới hạn vào auth;
  thông báo nghiệp vụ/details của wallet và các API khác được giữ nguyên.
- `mobile/lib/features/auth/presentation/screens/login_screen.dart`: kiểm tra tên
  2–255, password 8–128 theo Unicode code points, phone optional tối đa 20, format
  email cơ bản. Backend EmailStr vẫn là nguồn kiểm tra cuối; không thêm dependency
  hoặc tự đặt điều kiện số điện thoại khác schema.
- `mobile/lib/core/network/api_client.dart`: che `input` trong log validation vì
  Pydantic có thể trả lại password đã nhập. Không thay transport/auth refresh.
- `mobile/lib/features/auth/presentation/widgets/registration_purchase_consent.dart`:
  thêm giải thích khi purchase chưa được duyệt và server chưa yêu cầu công nợ;
  checkbox/viewer vẫn disabled đến khi tài liệu approved và verified. Giữ bốn ô,
  layout, theme, trạng thái độc lập và mặc định không tích.

Kiểm thử thêm/cập nhật:

- `backend/tests/test_registration_validation_contract.py`
- `mobile/test/auth_validation_errors_test.dart`
- `mobile/test/registration_validation_widget_test.dart`
- `mobile/test/auth_backend_contract_live_test.dart`
- `mobile/test/fixtures/registration_validation_422.json` — lỗi chẩn đoán synthetic
  lấy từ Backend thực, đã bỏ input; không phải payload của người dùng.
- `mobile/test/registration_consent_restoration_test.dart` — mở rộng helper để dùng
  AuthProvider thực trong widget test, không thay kỳ vọng consent hiện có.

Không sửa Backend application code, schema, APIs, runtime flags, pháp lý, history,
wallet/payment/debt/session/Pi/firmware. Các thay đổi có sẵn được giữ nguyên.

## 4. Kiểm thử đã chạy

| Kiểm tra | Kết quả |
| --- | --- |
| Backend auth/validation/account/purchase tests liên quan | 72 passed |
| Toàn bộ Backend | 845 passed, 65 skipped; 24 cảnh báo deprecation SQLite datetime adapter |
| Flutter analyzer | No issues found |
| Flutter tests liên quan | 74 passed |
| Toàn bộ Flutter | 151 passed, 2 skipped |
| Flutter AuthRepository → Backend HTTP thực, database mới | 1 passed; đăng ký/login/me thành công, 422/401 tiếng Việt, 0 approval/consent/giao dịch/phiên mua |
| Whitespace | `git diff --check` và kiểm tra file mới đạt |

Các test gồm: sai/thiếu trường, tên một ký tự, giới hạn dài, password Unicode,
hai dạng response 422, không hiển thị password, form sửa đúng rồi submit, payload
proof độc lập, checkbox purchase disabled đúng khi chưa approved, optional research,
draft không ghi consent, effective consent chỉ thành công với approved TEST fixtures,
hash/version changes, modal và layout 320px/1.5×/dark theme hiện có.

PostgreSQL/môi trường tùy chọn có test skipped. Flutter có hai test live opt-in
skipped trong full suite; test live đăng ký mới đã được chạy riêng với database
tạm, không dùng cổng 18000 hoặc database của người vận hành. Test live debt không
được chạy trong lượt này. Không kết luận phần cứng/điện thoại thật đã được kiểm tra.

Lệnh tái lập kiểm thử thông thường, từ repo root:

```bash
cd /Users/thanhhoa/Documents/Backend
PYTHONPATH=backend:edge/pi_gateway:. \
DATABASE_URL=sqlite:////private/tmp/registration-tests-unused.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=false DEBT_PROCESSING_JOB_ENABLED=false \
REGISTRATION_CONSENT_ENABLED=false REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=false \
.venv/bin/python -m pytest backend/tests -q
cd mobile
flutter analyze
flutter test test/auth_validation_errors_test.dart test/registration_validation_widget_test.dart test/registration_consent_restoration_test.dart test/terms_integrity_test.dart test/debt_management_test.dart test/auth_session_test.dart
flutter test
cd ..
git diff --check
```

Log, schema/422 đã bỏ input và harness HTTP tạm:
`/private/tmp/registration-422-investigation-fvyu8e7s/`.
Harness có marker TEST-only, database mới, debt/auto-pay OFF, từ chối cổng 18000
và tự dừng server. Nếu thư mục tạm còn tồn tại, có thể chạy lại riêng:

```bash
cd /Users/thanhhoa/Documents/Backend
.venv/bin/python /private/tmp/registration-422-investigation-fvyu8e7s/run_flutter_http_contract.py
```

## 5. Bước tiếp theo ngay bây giờ: rebuild Flutter, không bật debt

Backend hiện có đúng schema, không cần migrate hay restart để nhận các thay đổi
Flutter này. Không dừng tiến trình Backend của người vận hành.

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter devices
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
```

Trên điện thoại, đọc Wi-Fi IP Mac bằng `ipconfig getifaddr en0`, rồi chạy:

```bash
flutter run -d DEVICE_ID --dart-define=BASE_URL=http://IP_MAC_HIEN_TAI:18000
```

Thay DEVICE_ID/IP bằng kết quả thật, không dùng IP cũ. Địa chỉ Backend đã lưu trong
app được ưu tiên hơn dart-define, nên kiểm tra và sửa ở mục cấu hình nếu cần.

Nhập email hợp lệ, họ tên ít nhất 2 ký tự, password 8–128 và phone tối đa 20 hoặc
để trống. Trong preview, tự chọn Terms và Privacy sau khi đọc; research không bắt
buộc. Purchase vẫn khóa do chưa duyệt, không cần bật debt hoặc tạo approval giả
để đăng ký tài khoản preview. Thao tác này không tạo legal acceptance.
Nếu còn lỗi, thông báo mới sẽ nêu đúng field; cung cấp loc/type, không gửi password
hoặc token. Chưa có JSON lần cũ thì không quy kết field cụ thể cho lần cũ.

## 6. Muốn đọc/chọn agreement và đăng ký có hiệu lực

Dùng đúng [bộ academic review](legal/review-2026-10-21/academic-demo-2026-10-22/REVIEW.md)
và [runbook local publication](legal/review-2026-10-21/academic-demo-2026-10-22/LOCAL-PUBLICATION.md).
Chúng vẫn DRAFT; review hashes không phải approved hashes. Preview hiện tại vẫn
dùng manifest gốc, không tự thay bằng academic derivative chưa được duyệt.

Các bước còn cần con người:

1. Xác nhận operator/controller/liên hệ, phạm vi người thử nghiệm và sản phẩm vật
   lý, ngày hiệu lực, nguồn Terms v1.0; hoàn thiện retention, hosting/TLS/camera,
   khiếu nại/điều chỉnh và quy tắc nợ mô phỏng còn trống trong owner-inputs.
2. Duyệt Terms cùng summary, Privacy và purchase/debt riêng, gắn đúng byte/hash
   cuối với người có thẩm quyền, tham chiếu và timestamp thật. Không coi lựa chọn
   academic demo là phê duyệt pháp lý hoặc research opt-in.
3. Cho phép host HTTPS bất biến và publication registry local. Backup 0020 mới;
   dùng hai CLI trong runbook với generation thực tế. Không đổi env version/hash
   để giả lập approval; không truyền review còn DRAFT vào CLI.
4. Sau publication được phép, account API phải active và purchase API có
   approved_document; Flutter tải lại, xác minh hash/HTTPS và reset lựa chọn cũ.
   Người dùng tự đọc, chọn từng ô tương ứng và đăng ký. Research có thể tiếp tục
   không khả dụng nếu chưa có scope riêng được duyệt, không chặn account.
5. Dùng token của chính người thử nghiệm đọc hai history API để đối chiếu version,
   hash và timestamp. Không tạo consent bằng script. Debt và auto-pay vẫn OFF;
   thử checkout mô phỏng hoặc phần cứng là bước cho phép riêng.

Chưa xuất bản, phê duyệt, tạo consent hộ hoặc thực hiện payment trong lượt sửa lỗi.

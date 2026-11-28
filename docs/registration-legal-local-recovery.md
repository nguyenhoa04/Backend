# Khôi phục tài liệu đăng ký trong môi trường local

Bộ trình duyệt mới theo Option A — demo học thuật, ví ảo và nợ mô phỏng:
[academic-demo 22/10/2026](legal/review-2026-10-21/academic-demo-2026-10-22/REVIEW.md).
Đây là nội dung review chưa được phê duyệt/công bố; các hash DRAFT gốc và preview
hiện tại bên dưới không tự chuyển sang bộ mới.

Hồ sơ chuẩn bị duyệt tiếp theo: [bộ trình duyệt 21/10/2026](legal/review-2026-10-21/REVIEW.md)
và [lệnh publication/xác minh](legal/review-2026-10-21/PUBLICATION.md).
Các tài liệu trong bộ trình duyệt vẫn DRAFT; chưa có approval hoặc publication.

Ngày kiểm tra: 21/10/2026. Repository `/Users/thanhhoa/Documents/Backend`, nhánh
`feat/wallet-balance-guard-realtime`. Không commit/push, không bật thanh toán công nợ.

## Nguyên nhân và phần sửa

1. Flutter đã có bốn lựa chọn riêng, nhưng Backend tại cổng 18000 ban đầu trả
   **404** cho `GET /api/v1/account-terms/registration`. Backend nhánh hiện tại
   còn thiếu router, schema, service và migration account consent từ worktree
   `/private/tmp/Backend-registration-terms-v11`.
2. Database runtime cũ ở `0019` chưa có bảng account consent. Các tài liệu
   account Terms/summary/Privacy cũng chỉ có trong worktree đó. Đã nhập nguyên byte
   các bản DRAFT và manifest; không chỉnh nội dung pháp lý hoặc bản v1.0 hiện có.
3. `GET /api/v1/terms/current` trả `approved_document=null`, `generation=0`.
   `2026-10-v1` là cấu hình dự phòng, không phải bằng chứng đã phê duyệt.
   Vì vậy checkbox công nợ bị vô hiệu hóa đúng thiết kế.
4. Tiến trình Uvicorn cũ không bật reload, nên thay đổi mã không tự xuất hiện.
   Khi kiểm tra tiếp, tiến trình cũ đã dừng; không có tiến trình nào bị công cụ
   kiểm thử thay thế hoặc kết thúc.
5. URL mặc định trong Flutter còn `192.168.0.102:8000`. URL đã lưu trên điện thoại
   được ưu tiên hơn `--dart-define`. Phải kiểm tra mục địa chỉ Backend trong app.

Đã tích hợp account API, publication service, migration `20261019_0020`, schema
`account_consents` và kiểm tra trên các đường tạo user. Khi account policy có hiệu
lực, Terms + Privacy phải đúng generation/version/hash và xác nhận độc lập.
User/token/account evidence/purchase evidence được ghi trong cùng transaction.
Policy đã có hiệu lực tiếp tục được bắt buộc dù readiness flag bị tắt về sau.
Research không được tích sẵn; thiếu/hỏng tài liệu research không chặn hai consent
bắt buộc, và không thể tạo bằng chứng research từ tài liệu hỏng.

Giao diện navy/mint và bốn lựa chọn được giữ nguyên. Trạng thái
`ACCOUNT_POLICY_UNAVAILABLE` nay hiển thị thông báo trung tính chờ phê duyệt thay
vì báo lỗi hash. Tài liệu DRAFT có thể đọc/chọn trong preview nhưng không gửi
`account_consents`, research hoặc purchase acceptance có hiệu lực.

## Database đã chuẩn bị

| Vai trò | Đường dẫn |
| --- | --- |
| Database gốc, giữ nguyên | `backend/smart_vending_demo.db` — `0015` |
| Runtime trước đó, giữ nguyên | `/private/tmp/grab-and-go-local-e2e-20261021/runtime.db` — `0019` |
| Backup nhất quán read-only | `/private/tmp/registration-api-integration-xigaut73/runtime-backup-0019.db` |
| **Bản sao mới đã migrate** | `/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db` — `0020` |
| Backup trước migration mới, mode 0400 | `/private/tmp/grab-and-go-registration-e2e-20261021/before-account-migration.db` |

Đã dùng SQLite backup API, rồi chỉ migrate bản sao mới từ `0019` lên `0020`.
32 bảng dữ liệu cũ giữ nguyên từng giá trị, gồm 21 products, 10 inventory rows,
5 wallets, 153 sessions và 16 orders. Integrity/FK checks đạt. Migration chỉ thêm
3 bảng account; không seed legal approval hoặc consent. Registry account và purchase
đều chưa có tài liệu được phê duyệt. Không chạy migration trên database gốc/runtime cũ.
Các file `/private/tmp` là dữ liệu chuẩn bị tạm thời; người vận hành cần lưu backup
ở vị trí riêng tư bền vững trước E2E dài hạn.

## Xem DRAFT ở cổng 18000, không bật debt

Nếu terminal Backend cũ còn chạy, dùng Ctrl+C tại đúng terminal đó trước khi chạy.
Không chạy hai server trên cùng cổng. Bản sao mới đã ở `0020`, không cần migrate lại.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/preview.env
set +a
../.venv/bin/python -m alembic current
../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 18000 --workers 1
```

Profile này đặt chính xác:

```dotenv
DATABASE_URL=sqlite:////private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
AUTO_CREATE_TABLES=false
DEBT_SETTLEMENT_ENABLED=false
AUTO_PAY_ON_FINALIZE=false
MIN_WALLET_BALANCE_TO_UNLOCK=10000
DEBT_PROCESSING_JOB_ENABLED=false
REDIS_ENABLED=false
REGISTRATION_CONSENT_ENABLED=false
REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=true
```

Terminal khác:

```bash
curl --fail-with-body http://127.0.0.1:18000/api/v1/account-terms/registration
curl --fail-with-body http://127.0.0.1:18000/api/v1/terms/current
ipconfig getifaddr en0
cd /Users/thanhhoa/Documents/Backend/mobile
flutter devices
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
# Điện thoại thật: thay DEVICE_ID và IP bằng kết quả hiện tại.
flutter run -d DEVICE_ID --dart-define=BASE_URL=http://192.168.1.12:18000
```

IP Wi-Fi được kiểm tra gần nhất là `192.168.1.12`; không dùng lại IP mạng cũ
`192.168.0.103` khi đã đổi Wi-Fi. Trong app, sửa và lưu địa chỉ Backend tương ứng
nếu đã có URL cũ được lưu. Điện thoại và Mac cần cùng mạng. Không thêm `/api/v1`
vào địa chỉ gốc; ApiClient tự thêm prefix.

Kết quả preview: `mode=draft`, generation 0, ba nội dung Terms/summary/Privacy
được xác minh; nút đọc Terms/Privacy hoạt động, nhãn DRAFT rõ ràng. Người dùng
có thể thử đăng ký tài khoản trong preview sau khi chọn hai ô tài khoản nhưng
không có bằng chứng pháp lý được ghi. Checkbox mua hàng/công nợ vẫn bị khóa khi
chưa có thỏa thuận được duyệt; debt đang OFF nên không yêu cầu consent này để
tạo tài khoản preview. Không dùng preview để thử mua hàng có công nợ.

Muốn kiểm tra trạng thái bắt buộc chờ phê duyệt, dừng server preview rồi dùng cùng
lệnh startup nhưng source `approval-required.env`. Profile đó bật
`REGISTRATION_CONSENT_ENABLED=true`, tắt preview, giữ debt/auto-pay OFF. Khi chưa
có bundle hợp lệ, tài liệu và đăng ký trả `503 ACCOUNT_POLICY_UNAVAILABLE`.
Đây là chặn đúng, không phải lỗi để bỏ qua. Hai feature flags mới mặc định OFF;
chế độ legacy OFF giữ nguyên đăng ký cũ, không tạo account consent.

## Tài liệu và việc con người phải hoàn tất

Các hash dưới đây là **hash DRAFT**, không phải hash đã được pháp lý phê duyệt:

| File | SHA-256 |
| --- | --- |
| `docs/legal/terms-of-use-v1.1-draft.md` | `fd8a82c77aa0d421aab85e99afbf74b12b9bbf01c90c3eb6e46dad422b7a9aca` |
| `docs/legal/terms-registration-summary-v1.1-draft.md` | `87d5359eb0b97ddd7f637e262a317ea84464a343fd465b30f66fce6cc0b63ba9` |
| `docs/legal/privacy-policy-v1.0-draft.md` | `4369fb029bff58979f82678a58a38a62ffc6cc2360b4324398055980cd6d9c6d` |

- Terms/summary: xác nhận bên vận hành, liên hệ, ngày hiệu lực. Nguồn v1.0 đầy đủ
  chưa được tìm thấy trong các nguồn đã kiểm tra; cần cung cấp để đối chiếu quyền,
  nghĩa vụ và tỷ lệ rút gọn trước phê duyệt. Không tạo văn bản v1.0 thay thế.
- Privacy: xác nhận chủ thể kiểm soát, liên hệ, thời hạn lưu giữ/xóa, backup,
  hạ tầng và bên xử lý, vị trí máy chủ/chuyển dữ liệu, HTTPS/TLS thực tế. Giữ
  Option A: không lưu ảnh/video; phân biệt frame tạm, AI inference và live preview.
- Purchase/debt: rà soát `purchase-and-debt-agreement-v1.0-review.txt`; nội dung
  vẫn ghi DRAFT/chưa phê duyệt và còn quy trình khiếu nại/điều chỉnh để trống.
  Email `thanhhoa250604gmail.com` thiếu `@`, cần chủ sở hữu xác nhận, không tự sửa.
  Dòng “Đã phê duyệt” trong nội dung không phải hồ sơ approval của registry.
- Thông tin/phạm vi nghiên cứu riêng chưa có bản được duyệt. Có thể để consent
  AI vô hiệu hóa trong active mode; không ảnh hưởng đăng ký.
- Người có thẩm quyền phải duyệt **artifact cuối, summary và hash**, ghi danh tính,
  hồ sơ tham chiếu và thời điểm có timezone. Tạo artifact cuối riêng; giữ nguyên
  mọi draft và phiên bản cũ. Không chỉ xóa chữ DRAFT rồi coi là đã được duyệt.

## Xuất bản sau khi có phê duyệt thật — chưa thực hiện

1. Chuẩn bị bản cuối và host HTTPS bất biến. Nội dung phải UTF-8, LF, không BOM,
   CR/NUL, tối đa 1 MiB; phục vụ `Content-Type: text/plain; charset=utf-8`, không
   redirect. Hash trên byte gốc, không HTML/Markdown đã render. Certificate phải
   được Mac và điện thoại tin cậy; không dùng `curl -k` hoặc tắt xác minh TLS.
2. Kiểm tra từng URL từ Mac và điện thoại, đối chiếu SHA-256 với hash người duyệt
   xác nhận độc lập. Không tự công bố từ repo bằng HTTP cổng 18000.
3. Sao lưu bản runtime `0020` khi đã dừng server, vào tên backup mới. Không ghi đè
   backup `0019` và không thay đổi lịch sử đồng ý.
4. Tạo manifest bundle thật dựa trên `docs/legal/account-publication.example.json`.
   Placeholder trong ví dụ cố ý không hợp lệ. Paths tương đối với manifest;
   Terms có thêm `summary_file` và `summary_sha256`. Optional research chỉ thêm khi
   phạm vi riêng cũng đã được duyệt. Công cụ account từ chối DRAFT và kiểm tra
   HTTPS/hash của cả hai tài liệu trước khi đổi policy atomically.

Chỉ chạy block dưới **sau phê duyệt thật**. Điền các biến bằng dữ liệu hồ sơ đã
duyệt; không dùng TEST metadata hoặc tự đặt timestamp để thay phê duyệt:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/approval-required.env
set +a
../.venv/bin/python -m app.cli.account_documents --help
../.venv/bin/python -m app.cli.terms_documents --help

# ACCOUNT_MANIFEST, APPROVER, APPROVAL_REFERENCE, APPROVAL_TIMESTAMP là dữ liệu thật.
# Generation lần đầu là 0; đọc lại API/policy trước những lần xuất bản sau.
../.venv/bin/python -m app.cli.account_documents \
  --manifest "${ACCOUNT_MANIFEST:?manifest đã được duyệt}" \
  --approver "${APPROVER:?danh tính người duyệt thật}" \
  --approval-reference "${APPROVAL_REFERENCE:?hồ sơ duyệt thật}" \
  --approval-timestamp "${APPROVAL_TIMESTAMP:?ISO-8601 có timezone}" \
  --expected-generation 0

../.venv/bin/python -m app.cli.terms_documents \
  --file "${PURCHASE_FILE:?artifact cuối đã được duyệt}" \
  --version "${PURCHASE_VERSION:?phiên bản được duyệt}" \
  --url "${PURCHASE_HTTPS_URL:?URL HTTPS bất biến}" \
  --sha256 "${PURCHASE_SHA256:?hash được duyệt độc lập}" \
  --approver "${APPROVER:?}" \
  --approval-reference "${PURCHASE_APPROVAL_REFERENCE:?hồ sơ duyệt purchase}" \
  --approval-timestamp "${PURCHASE_APPROVAL_TIMESTAMP:?ISO-8601 có timezone}" \
  --expected-generation 0
```

CLI purchase hiện có kiểm tra approval metadata + HTTPS/hash, nhưng không tự xác
minh thẩm quyền người duyệt hoặc cấm nhãn DRAFT. Tuyệt đối không đưa file draft/review
hiện tại vào CLI này. Publication account/purchase là hai policy riêng; lỗi ở một
policy không có nghĩa policy kia đã được công bố. Không bật debt để ép UI hoạt động.

Sau publication, chạy Backend với `approval-required.env`; kiểm tra account API
`mode=active`, Terms/Privacy `status=APPROVED`, generation >0; purchase API có
`approved_document` và generation >0. Flutter tải/xác minh lại, xóa mọi lựa chọn
cũ; người dùng tự đọc và chọn từng ô. Không copy consent từ draft hoặc người khác.
Đăng ký mới phải gửi hai proof account riêng và proof purchase riêng nếu chọn;
research bỏ chọn vẫn đăng ký được. Kiểm tra history bằng token chính người dùng
qua `/api/v1/account-terms/history` và `/api/v1/terms/history`.

Giữ `DEBT_SETTLEMENT_ENABLED=false` và `AUTO_PAY_ON_FINALIZE=false` xuyên suốt
việc sửa đăng ký. Bật thanh toán, thử phần cứng và giao dịch là bước duyệt riêng
trong `docs/local-debt-e2e-activation-checklist.md`. Các hướng dẫn cũ gọi `0019`
là head đã lỗi thời cho phần account consent mới: head hiện tại là `0020`.

## Kiểm thử và khôi phục

Lệnh kiểm thử không dùng database runtime hay thiết bị vật lý:

```bash
cd /Users/thanhhoa/Documents/Backend
PYTHONPATH=backend:edge/pi_gateway:. \
DATABASE_URL=sqlite:////private/tmp/registration-tests-unused.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=false DEBT_PROCESSING_JOB_ENABLED=false \
REGISTRATION_CONSENT_ENABLED=false REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=false \
.venv/bin/python -m pytest backend/tests -q
cd mobile
flutter analyze
flutter test test/registration_consent_restoration_test.dart test/terms_integrity_test.dart test/debt_management_test.dart
flutter test
cd ..
git diff --check
```

Backend test suite tự sử dụng fixture databases; không đặt `AUTO_PAY_ON_FINALIZE=false`
cho toàn bộ process pytest vì test cấu hình readiness kiểm tra cả mặc định true của
`Settings(_env_file=None)`. Test fixtures đặt flags theo từng tình huống; runtime
preview vẫn luôn auto-pay OFF. Chạy pytest từ repo root với PYTHONPATH như trên
để các test tích hợp tìm được `edge.pi_gateway`.

Đã rehearsal HTTP preview và strict-no-approval trên server loopback tạm, không
thay listener đang chạy. Không phê duyệt tài liệu thật hoặc tạo consent người dùng
trong runtime. Các approval/consent synthetic chỉ tồn tại trong test fixtures.

Rollback preview: Ctrl+C tại terminal server mới; database cũ và backup không bị
sửa. Không downgrade/xóa bảng khi đã có approval hoặc lịch sử consent; migration
`0020` từ chối downgrade nếu có lịch sử. Khôi phục backup thành một database mới
và trỏ server vào đó khi cần điều tra, không ghi đè hoặc xóa lịch sử đã phát sinh.

## Kết quả cuối cùng

| Kiểm tra | Kết quả |
| --- | --- |
| Toàn bộ Backend tests | **837 passed, 65 skipped**; 24 cảnh báo deprecation SQLite datetime adapter |
| Flutter analyzer | **No issues found** |
| Flutter registration/terms/debt tests | **63 passed** |
| Toàn bộ Flutter tests | **140 passed, 1 skipped** |
| HTTP loopback cổng 18000 | DRAFT: 200, đủ 3 nội dung và hash đúng; chưa approval ở effective mode: 503 và không tạo user |
| Migration copy 0019 → 0020 | Đạt; 32 bảng cũ giữ nguyên, integrity/FK đạt, không seed approval/consent |
| `git diff --check` và kiểm tra whitespace file mới | Đạt |

Các test skipped yêu cầu môi trường tùy chọn, gồm PostgreSQL/disposable live
Backend harness; không suy ra đã kiểm tra PostgreSQL hoặc điện thoại thật từ kết
quả này. HTTP server kiểm thử đã tự dừng. Chưa chạy đăng ký có hiệu lực bằng tài
liệu thật vì còn thiếu approval/publication; đăng ký thành công và atomic consent
đã được kiểm tra bằng approval fixtures tổng hợp trong database biệt lập.

Lần chạy toàn bộ Backend đầu tiên thiếu PYTHONPATH nên có lỗi import `edge`;
lần chạy tiếp có một test readiness bị ảnh hưởng bởi biến AUTO_PAY_ON_FINALIZE
áp cho toàn process. Đã sửa lệnh/môi trường kiểm thử như block trên; lần chạy
cuối không còn test lỗi, không sửa payment logic để làm test đạt.

Các file thuộc riêng lượt sửa này (không tính những thay đổi có sẵn):

- `.gitattributes`
- `backend/app/api/v1/api.py`
- `backend/app/api/v1/endpoints/account_terms.py`
- `backend/app/api/v1/endpoints/admin_users.py`
- `backend/app/cli/account_documents.py`
- `backend/app/core/config.py`
- `backend/app/db/account_consent_guards.py`
- `backend/app/db/base.py`
- `backend/app/models/account_consent.py`
- `backend/app/schemas/account_consent.py`
- `backend/app/schemas/user.py`
- `backend/app/services/account_consent_service.py`
- `backend/app/services/admin_user_service.py`
- `backend/app/services/registration_preview.py`
- `backend/app/services/user_service.py`
- `backend/migrations/versions/20261019_0020_account_consent.py`
- `backend/tests/test_account_consent.py`
- `backend/tests/test_account_consent_migration.py`
- `backend/tests/test_account_publication.py`
- `backend/tests/test_debt_foundation.py`
- `backend/tests/test_historical_migration_repairs.py`
- `docs/legal/account-publication.example.json`
- `docs/legal/draft-manifest.json`
- `docs/legal/privacy-policy-v1.0-draft.md`
- `docs/legal/terms-of-use-v1.1-draft.md`
- `docs/legal/terms-registration-summary-v1.1-draft.md`
- `docs/registration-legal-local-recovery.md`
- `mobile/lib/features/auth/presentation/providers/registration_terms_controller.dart`
- `mobile/test/registration_consent_restoration_test.dart`

`.env`, database gốc, draft/review purchase có sẵn, mã Pi và các thay đổi payment/
wallet/session trước đó được đối chiếu hash và giữ nguyên. Toàn bộ log, so sánh
database và danh sách file thay đổi nằm tại
`/private/tmp/registration-api-integration-xigaut73/`.

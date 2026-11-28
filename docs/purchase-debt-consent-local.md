# Thỏa thuận mua hàng và công nợ: chuẩn bị local

Ngày rà soát: 21/10/2026. Repository `/Users/thanhhoa/Documents/Backend`, branch
`feat/wallet-balance-guard-realtime`. Không thay đổi `.env`, database, schema hoặc
logic tài chính. Các thay đổi có sẵn trong worktree được giữ lại.

## Dự thảo để duyệt

Toàn văn: [purchase-and-debt-agreement-v1.0-draft.txt](legal/purchase-and-debt-agreement-v1.0-draft.txt).
Phiên bản đề xuất `purchase-debt-v1.0-draft`, **DRAFT — NOT EFFECTIVE**.
Đây là văn bản mới để người vận hành rà soát, không phải phê duyệt pháp lý.
Nội dung dành cho ví/công nợ mô phỏng trong môi trường phát triển cục bộ.

Tài liệu giải thích: chỉ thanh toán sau xác minh SESSION_FINAL; trừ tối đa số dư
ví, phần thiếu ghi nợ; ví 0 không có debit; hoàn tất phiên khác thanh toán đủ;
nạp ví ưu tiên trả nợ; lần mở tủ sau cần hết nợ và tối thiểu 10.000 VND; quyền
kiểm tra/phản ánh và chấp thuận riêng. Không đặt lãi/phí/thời hạn trả nợ chưa được
duyệt. Danh tính vận hành, liên hệ, quy trình phản ánh, ngày hiệu lực và phê duyệt
vẫn cần hoàn thiện.

File dùng `utf8-plain-text-v1`: UTF-8, LF, không BOM/CR/NUL, không Markdown cần
biến đổi. Flutter hiển thị đúng văn bản từ cùng buffer được băm. Không đóng gói
file này thành approved asset hoặc tự nạp vào registry. Giữ nguyên bản dự thảo;
bản cuối sau duyệt phải là artifact riêng, có phiên bản và hash được duyệt riêng.

SHA-256 bản dự thảo:
`dbb5b2349d6be90bb71d4f9db8b39e4159d24e74b5d81d31e96a7eed0ace7815`.
Đây là hash nhận diện bản review, không phải chứng nhận phê duyệt.

## Cơ chế hiện có và phần hoàn thiện

- `0016`: công nợ, phân bổ trả nợ, lịch sử chấp thuận legacy; `0017`: bảo vệ
  nghiệp vụ trả nợ; `0018`: trạng thái partial payment; `0019`: registry và bằng
  chứng consent bất biến. Không cần migration mới cho tài liệu này.
- `TermsDocumentService` công bố qua URL HTTPS không redirect, MIME
  `text/plain; charset=utf-8`, kiểm tra byte/hash, approval metadata và generation.
  CLI `app.cli.terms_documents` thực hiện tạo draft + approve trong cùng transaction;
  **CLI này là publication, không phải lệnh lưu nháp chưa duyệt**.
- `TermsAcceptanceService` xác minh version/hash hiển thị, snapshot đã lưu và
  nội dung HTTPS; khóa/recheck policy trước ghi evidence. Replay giữ timestamp
  gốc; lịch sử append-only. Consent legacy không tự trở thành verified consent.
- `GET /api/v1/terms/current`, `GET/POST /api/v1/terms/acceptance`,
  `GET /api/v1/terms/history` đã cung cấp metadata, ghi nhận và lịch sử owner-scoped.
  Account Terms/Privacy và optional AI research là phạm vi khác.
- Registration hiển thị tài liệu đã được duyệt và yêu cầu tự chọn checkbox trước
  gửi version/hash cùng tài khoản. Không có approval vẫn có thể tạo danh tính
  không kèm consent; backend chặn mở tủ có công nợ khi thiếu current consent.
- Người dùng hiện có đi từ hành động chấp thuận tại cảnh báo unlock/công nợ đến
  `/terms`, đọc nguyên văn, tự chọn checkbox rồi bấm chấp thuận. Không tự mở tủ.
  Login, ví, top-up và trả nợ không bị khóa bởi consent.
- UI đã gọi tên rõ “Thỏa thuận mua hàng & công nợ” và cơ chế trả nợ. Lần bấm
  chấp thuận nay gắn với toàn bộ identity mà người dùng đã chọn
  (document/version/URL/hash/generation), ngăn callback cũ chấp thuận bản mới.
- Guard mở tủ, authorization polling, tạo đơn và finalization/recovery đã kiểm tra
  current consent khi bật debt. Không thay đổi các kiểm tra hoặc logic này.

## Trạng thái dữ liệu được đọc

`backend/smart_vending_demo.db`: revision `20261008_0015`, chưa có registry `0019`.
Bản đã rehearsal `/private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db`:
revision `20261017_0019`, `terms_documents=0`, `terms_consent_evidence=0`, generation
0. Không có hồ sơ để suy ra phê duyệt hoặc chấp thuận hợp lệ.

Không chạy migrations/publication/consent vào hai file này trong công việc này.
Không sửa TEST-only terms; test fixtures không phải tài liệu pháp lý cho runtime.

## Kiểm thử biệt lập

Từ root repository:

```bash
.venv/bin/python -B -m pytest -q \
  backend/tests/test_purchase_agreement_draft.py \
  backend/tests/test_verified_terms.py \
  backend/tests/test_partial_payment_activation.py \
  backend/tests/test_debt_management_e2e.py \
  backend/tests/test_debt_rollback_safety.py \
  backend/tests/test_debt_repayment.py \
  backend/tests/test_partial_settlement.py \
  backend/tests/test_wallet_balance_guard.py
cd mobile
flutter test --no-pub test/terms_integrity_test.dart test/debt_management_test.dart
flutter test --no-pub
flutter analyze --no-pub
```

Backend dùng fixture database in-memory/temporary, network terms được mock với
nội dung TEST FIXTURE ONLY. Không công bố dự thảo thật, không tạo consent cho user
thật. Test bổ sung xác nhận ngay cả flag/config/hash draft cũng không tạo approval
hoặc evidence; callback cũ không thể chấp thuận bản mới; màn hình 320px, 1,5× chữ,
sáng/tối vẫn thao tác được. PostgreSQL cần database disposable được cấp riêng.

Kết quả thực tế của lượt này:

| Kiểm tra | Kết quả |
| --- | --- |
| Backend theo lệnh ở trên | 235 passed, 32 skipped; các case PostgreSQL chưa có DB disposable |
| Hai test draft sau khi chốt nội dung | 2 passed; là tập con của suite trên |
| Flutter targeted consent/debt | 41 passed |
| Toàn bộ Flutter suite | 118 passed, 1 skipped; live loopback E2E opt-in chưa chạy |
| Flutter analyzer cuối | No issues found |
| Dart format | 6 files, 0 thay đổi ở lượt kiểm tra cuối |
| `git diff --check` | Pass |

Ba widget test thất bại ở lượt đầu vì thao tác trước khi layout cuộn được cập
nhật; đã thêm chờ frame và chỉ định scrollable ngoài cho màn hình có vùng văn
bản cuộn lồng nhau. Lượt targeted và full suite cuối đều đạt. Không có xác minh
hardware, giao dịch thật hoặc approval thực tế từ các kết quả tự động này.

Log/XML và snapshot kiểm tra bảo toàn:
`/private/tmp/purchase-consent-mpppbr7z/`. Hash database gốc trước/sau vẫn là
`720f193ea69befd5f2e704146aea6819c402b79c817736f10f2912ede4070541`;
bản rehearsal vẫn là
`2da401394fd6129175c738e31c27b738f54297358a9c2224fcee7950b5bce7f4`.
Các file đã có trước lượt này chỉ thay đổi ở sáu file Flutter được liệt kê dưới;
`.env`, Backend/Pi code, TEST-only terms và dữ liệu có sẵn giữ nguyên.

## File thay đổi trong lượt này

| File | Thay đổi |
| --- | --- |
| `docs/legal/purchase-and-debt-agreement-v1.0-draft.txt` | Thêm toàn văn dự thảo, không đăng ký approval |
| `docs/purchase-debt-consent-local.md` | Báo cáo và hướng dẫn thủ công này |
| `backend/tests/test_purchase_agreement_draft.py` | Profile byte và draft isolation qua API |
| `mobile/lib/features/debt/presentation/widgets/terms_consent.dart` | Nhãn, giải thích và checkbox riêng cho thỏa thuận mua hàng/công nợ |
| `mobile/lib/features/debt/presentation/screens/terms_screen.dart` | Nội dung hướng dẫn và gửi đúng identity đã chọn |
| `mobile/lib/features/debt/presentation/providers/debt_provider.dart` | Từ chối callback của identity cũ |
| `mobile/lib/features/auth/presentation/screens/login_screen.dart` | Làm rõ tên thỏa thuận trong nhắc đăng ký |
| `mobile/test/terms_integrity_test.dart` | Identity race, responsive sáng/tối, cập nhật lời gọi provider |
| `mobile/test/debt_management_test.dart` | Chờ layout cuộn ổn định trước bấm; giữ các thay đổi test có sẵn |

## Các bước thủ công còn lại — chưa thực hiện

1. Hoàn thiện nội dung và thông tin còn trống, xác nhận ngưỡng local 10.000 VND,
   phạm vi ví mô phỏng và quy trình khiếu nại. Nhận phê duyệt thực tế cho artifact
   cuối, gồm người duyệt, hồ sơ tham chiếu, thời điểm có timezone và hash chính xác.
   Không dùng trạng thái DRAFT hoặc metadata “TEST FIXTURE ONLY” để thay bước này.
2. Xác nhận database local đích; tạo backup nhất quán và bản làm việc mới. Bản
   rehearsal đã ở `0019` có thể được copy bằng SQLite backup API sang database dev
   riêng sau khi xác nhận nó vẫn khớp hash rehearsal. Không migration database gốc
   `0015` trong phạm vi công việc này. Với bản copy khác, rehearsal `upgrade head`
   và kiểm tra bảo toàn dữ liệu trước; không dùng autogenerate để sửa drift cũ.
3. Sau khi được phép công bố, host đúng artifact đã duyệt tại HTTPS bất biến,
   certificate hợp lệ, không redirect, đúng MIME; kiểm tra byte/hash từ Mac và thiết
   bị Flutter. Hash của draft không phải hash phê duyệt của bản cuối.
4. Chỉ sau phê duyệt, dùng CLI dưới đây với giá trị thực và **DATABASE_URL của
   bản dev riêng đã xác nhận**. Không chạy với file draft hoặc DB gốc. Lệnh
   `--help` chỉ mô tả tham số; lệnh publication bên dưới sẽ thay đổi registry.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv/bin/python -B -m app.cli.terms_documents --help

# Chỉ thực hiện sau phê duyệt; đặt các biến này từ hồ sơ thực tế.
# LOCAL_DEBT_DATABASE_URL: sqlite:////absolute/path/to/confirmed-dev-copy.db
# APPROVED_FILE: artifact cuối riêng, KHÔNG phải file -draft.txt
# CURRENT_GENERATION: đọc từ /api/v1/terms/current của đúng DB đích
DATABASE_URL="${LOCAL_DEBT_DATABASE_URL:?}" AUTO_CREATE_TABLES=false \
DEBT_SETTLEMENT_ENABLED=false DEBT_PROCESSING_JOB_ENABLED=false \
../.venv/bin/python -B -m app.cli.terms_documents \
  --file "${APPROVED_FILE:?}" --version "${APPROVED_VERSION:?}" \
  --url "${APPROVED_HTTPS_URL:?}" --sha256 "${APPROVED_SHA256:?}" \
  --approver "${ACTUAL_APPROVER:?}" \
  --approval-reference "${ACTUAL_APPROVAL_REFERENCE:?}" \
  --approval-timestamp "${ACTUAL_APPROVAL_TIMESTAMP:?}" \
  --expected-generation "${CURRENT_GENERATION:?}"
```

5. Sau khi xác nhận publication và được phép kích hoạt local, khởi động đúng bản
   dev riêng với cấu hình dưới đây. Các lệnh chỉ để thao tác thủ công về sau;
   chưa chạy, không sửa `.env` gốc. Không kết nối Pi/hardware trong bước xem UI.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
DATABASE_URL="${LOCAL_DEBT_DATABASE_URL:?}" AUTO_CREATE_TABLES=false \
DEBT_SETTLEMENT_ENABLED=true AUTO_PAY_ON_FINALIZE=true \
MIN_WALLET_BALANCE_TO_UNLOCK=10000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false ../.venv/bin/python -m uvicorn main:app \
  --host 127.0.0.1 --port 8000

# Terminal khác; URL loopback dành cho Flutter macOS trên cùng Mac.
cd /Users/thanhhoa/Documents/Backend/mobile
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:8000
```

Nếu Flutter đã lưu Backend URL khác, chọn Edit Backend tại màn hình đăng nhập
và đặt đúng URL local; giá trị đã lưu có thể ưu tiên hơn dart-define. Đăng nhập
tài khoản thử nghiệm được phép, đọc bản đầy đủ ở registration hoặc `/terms`, tự
chọn và gửi chấp thuận. Kiểm tra `/terms/acceptance` và `/terms/history` của chính
user; không dùng SQL chèn consent hoặc copy consent TEST sang runtime.

Kiểm thử tài chính sau đó dùng user/session/cabinet TEST, ví mô phỏng và final
evidence giả lập trong harness, không gọi thiết bị vật lý: 50.000/65.000 → trừ
50.000, nợ 15.000, session completed; nạp 25.000 → nợ 0, ví 10.000; thiếu consent,
còn nợ hoặc ví 9.999 phải bị chặn. Retry không tạo debit/debt lặp. Tác vụ E2E
hardware cần phê duyệt riêng.

Không xoay phiên bản điều khoản khi còn phiên đang mua: cơ chế hiện tại kiểm tra
current consent cả ở finalize/recovery, nên thay phiên bản giữa phiên có thể làm
checkout chờ chấp thuận mới. Chọn lúc không có phiên hoạt động để công bố. Việc
bỏ yêu cầu này hay giữ quyền theo phiên cần quyết định/chỉnh sửa chính sách riêng.

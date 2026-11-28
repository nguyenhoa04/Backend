# Chuẩn bị local E2E: Partial Payment + Automatic Debt

Ngày kiểm tra: 21/10/2026. Backend source:
`/Users/thanhhoa/Documents/Backend`, branch `feat/wallet-balance-guard-realtime`.
**Chỉ bản sao đã migration; database gốc và `.env` giữ nguyên. Chưa kích hoạt
Backend local thật, Pi, UART, camera hoặc lệnh mở tủ.**

## Database và dữ liệu được bảo toàn

| Vai trò | Đường dẫn / revision |
|---|---|
| Database gốc | `backend/smart_vending_demo.db` — `20261008_0015` |
| Backup cũ đã xác minh | `/private/tmp/local-price-update-xi96bmkw/before-prices.db` — trước lần đổi giá |
| Backup mới, có giá hiện tại | `/private/tmp/debt-runtime-rehearsal-cawiej1o/source-backup.db` |
| **Database chuẩn bị kích hoạt** | **`/private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db` — `20261017_0019`** |
| Profile riêng, chưa nạp vào runtime | `/private/tmp/debt-runtime-rehearsal-cawiej1o/rehearsal.env` |

Backup cũ đạt integrity/FK và đúng hash lưu trước đó; giá trong backup cũ chưa
phải giá hiện tại, nên không dùng nó làm nguồn chuẩn bị mới. Đã tạo backup nhất
quán mới bằng SQLite backup API từ kết nối nguồn read-only, rồi migration trên
file copy mới. Tất cả artifacts/database copies nằm trong thư mục riêng tư 0700.

`0016`, `0017`, `0018`, `0019` đều thành công; sau từng bước so sánh toàn bộ hàng
và SQL schema của 25 bảng nghiệp vụ cũ. **81.213 hàng được bảo toàn**, gồm:

- 21 sản phẩm, 10 dòng tồn kho; canonical SKU/ID, quantity và calibration giữ nguyên.
- 5 ví: số dư và lịch sử giao dịch không đổi.
- 153 shopping sessions, 16 orders và toàn bộ order items giữ nguyên.
- Cart/snapshot, payment attempts, idempotency records và các bảng cũ khác giữ nguyên.

Integrity check đạt, FK violations bằng 0. Chạy lại `upgrade head` không đổi dữ
liệu/schema logic. Database gốc vẫn có hash
`720f193ea69befd5f2e704146aea6819c402b79c817736f10f2912ede4070541`.

Hash bản đã migration, trước khi có bất kỳ publication/consent mới:
`2da401394fd6129175c738e31c27b738f54297358a9c2224fcee7950b5bce7f4`.
File kiểm chứng: `migrated-copy.db.sha256`, `results.json`,
`activation-readiness.json` trong thư mục artifact.

Giá giữ nguyên như database local đã cập nhật: Pepsi 15.000đ, Milo 12.000đ,
Pocky 30.000đ, Nabati 10.000đ, TH Milk 12.000đ.
23 nhóm schema drift được review ở rehearsal trước là khác biệt đã có, không
được tự apply autogenerate/DROP unique constraint. Lượt này không sửa các bảng
cũ để che drift; không có blocker migration `0016–0019` trên bản sao SQLite.

## Cấu hình đã chuẩn bị

```dotenv
DATABASE_URL=sqlite:////private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db
AUTO_CREATE_TABLES=false
DEBT_SETTLEMENT_ENABLED=true
AUTO_PAY_ON_FINALIZE=true
MIN_WALLET_BALANCE_TO_UNLOCK=10000
DEBT_PROCESSING_JOB_ENABLED=false
REDIS_ENABLED=false
```

Đây là nội dung `rehearsal.env` riêng, không phải `.env` gốc được thay đổi.
Database trong profile là bản pristine sau migration, không phải file case test.
Không tự chạy scheduler, không backfill khoản nợ hoặc consent cho dữ liệu cũ.

## Kiểm thử trên dữ liệu test biệt lập

Mỗi case copy database đã migration vào một file riêng, thêm tài khoản/cabinet
TEST, tái sử dụng các canonical Product hiện có và giá thật của bản copy. Không
tạo duplicate canonical products, không đổi stock/carts/orders/wallets cũ.
Sau mỗi case kiểm tra hash của tất cả hàng lịch sử, integrity và FK.

| Ca kiểm tra | Kết quả |
|---|---|
| Pepsi + Pocky + 2 Nabati | 15.000 + 30.000 + 2 × 10.000 = **65.000đ** |
| Ví ban đầu 50.000đ | **Một PURCHASE 50.000đ**, ví còn **0đ**, một debt **15.000đ** |
| Kết quả checkout | `COMPLETED` + `SETTLED_WITH_DEBT`; order `partially_paid`; session `completed` |
| Duplicate final / 4 yêu cầu đồng thời / restart | Không trừ tiền, tạo nợ hoặc giảm stock lặp lại |
| `REVIEW_REQUIRED` | Không debit hoặc tạo debt |
| Còn nợ | Chặn unlock |
| Trả đủ 15.000đ, ví 0đ | Vẫn chặn unlock |
| Hết nợ, ví 9.999đ | Chặn unlock |
| Hết nợ, ví 10.000đ | Cấp session authorized cho cabinet TEST, không có Pi thật polling |

Pi Gateway dùng durable outbox thực và Backend API trên database case: nhận ACK
trên, chịu được mất response sau commit và đọc lại sau restart. SessionController
vẫn giữ session khi door/lock unknown; chỉ giải phóng sau trạng thái an toàn được
giả lập trong test. Bridge là test double, không có serial/camera được mở.

Flutter HTTP/WebSocket chạy thật tới server test `127.0.0.1` ở cổng ngẫu nhiên,
database case riêng và tắt lifespan. Cả worktree chính và UI redesign đều:

- Nhận receipt `SETTLED_WITH_DEBT`, charged 50.000đ, debt 15.000đ, total 65.000đ.
- Bị từ chối mở session tiếp theo khi còn nợ.
- Top-up mô phỏng 25.000đ: trả nợ 15.000đ trước, ví còn 10.000đ.
- Retry cùng top-up key không ghi nhận lần hai; REST/WebSocket reconnect cập nhật
  `paid`, debt 0, giữ bằng chứng capture ban đầu.
- Đủ điều kiện cho session TEST kế tiếp. Server test đã dừng sau kiểm tra.

Kết quả thực tế:

- Suite migrated-copy: **20 passed, 1 skipped**; case skip là Flutter opt-in được
  chạy riêng sau đó và **1 passed**, kiểm tra cả hai Flutter worktree.
- Backend/Pi regressions liên quan: **116 passed**.
- Harness Flutter loopback cũ với tham số mặc định: **1 passed**, giữ tương thích.
- Widgets receipt/catalog: **12 passed ở mỗi Flutter worktree**, gồm 320px,
  text scale 1,5×, sáng/tối và ngưỡng 10.000đ.
- Analyzer cả hai worktree: không có lỗi. `git diff --check`: đạt.
- Có deprecation warnings hiện hữu của WebSocket libraries; không có test fail.

Logs: `integration.log`, `loopback.log`, `canonical-flutter-{main,redesign}.log`,
`canonical-flutter-results.json`, `regressions.log`,
`original-loopback-compatibility.log` và các XML trong thư mục artifact.
`canonical-settlement-receipt.json` là receipt tài khoản TEST, không phải giao dịch thật.

## Approval và consent còn thiếu

Bản database chuẩn bị kích hoạt có **0 terms documents, 0 approvals, 0 consent
evidence**, policy generation **0**. Tests dương dùng fixture TEST-ONLY trên các
file case riêng; các fixture đó không có giá trị phê duyệt hoặc acceptance pháp
lý và không được đưa vào database chuẩn bị kích hoạt.

Trước khi test với người tham gia thật cần có văn bản mua hàng/công nợ được người
có trách nhiệm phê duyệt thực sự cho môi trường thử nghiệm, phiên bản, nội dung
UTF-8 plain text, HTTPS URL truy cập được, SHA-256 đối chiếu độc lập, người duyệt,
approval reference và timestamp có timezone. Văn bản phải phù hợp cơ chế partial
payment/debt và minimum 10.000đ. Không tự dùng DRAFT account terms/Privacy hoặc
file TEST-ONLY để thay thế. Người test tự đọc và chấp thuận qua UI/API; không
auto-tick, bulk insert consent hoặc suy diễn từ legacy acceptance.

## Lệnh kích hoạt local lần đầu — CHƯA THỰC THI

Chỉ dùng sau khi được cho phép kích hoạt local và có hồ sơ duyệt thật. Chuẩn bị
các biến môi trường từ hồ sơ đó bằng `export` trước khi chạy. Không gán placeholder
hoặc TEST fixture thành approval. Bước publication bên dưới có ghi registry vào
**bản copy**, chưa được thực hiện trong nhiệm vụ này.

Các biến bắt buộc: `APPROVED_TERMS_FILE`, `APPROVED_TERMS_VERSION`,
`APPROVED_TERMS_URL`, `APPROVED_TERMS_SHA256`, `TERMS_APPROVER`,
`TERMS_APPROVAL_REFERENCE`, `TERMS_APPROVAL_TIMESTAMP`.

```bash
bash <<'ACTIVATE_LOCAL'
set -euo pipefail
cd /private/tmp/debt-runtime-rehearsal-cawiej1o
shasum -a 256 -c migrated-copy.db.sha256

cd /Users/thanhhoa/Documents/Backend
set -a
source /private/tmp/debt-runtime-rehearsal-cawiej1o/rehearsal.env
set +a
[[ "$DATABASE_URL" == 'sqlite:////private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db' ]]
[[ "$MIN_WALLET_BALANCE_TO_UNLOCK" == 10000 ]]
[[ "$DEBT_SETTLEMENT_ENABLED" == true && "$AUTO_PAY_ON_FINALIZE" == true ]]
[[ "$AUTO_CREATE_TABLES" == false && "$DEBT_PROCESSING_JOB_ENABLED" == false ]]

: "${APPROVED_TERMS_FILE:?Provide the actually approved file}"
: "${APPROVED_TERMS_VERSION:?Provide the approved version}"
: "${APPROVED_TERMS_URL:?Provide the real HTTPS URL}"
: "${APPROVED_TERMS_SHA256:?Provide the independently verified SHA-256}"
: "${TERMS_APPROVER:?Provide the actual approver}"
: "${TERMS_APPROVAL_REFERENCE:?Provide the actual approval reference}"
: "${TERMS_APPROVAL_TIMESTAMP:?Provide the real timestamp with timezone}"
export PURCHASE_TERMS_VERSION="$APPROVED_TERMS_VERSION"
export PURCHASE_TERMS_DOCUMENT_URL="$APPROVED_TERMS_URL"
export PURCHASE_TERMS_DOCUMENT_SHA256="$APPROVED_TERMS_SHA256"

cd backend
../.venv/bin/python -B -m alembic current
shasum -a 256 "$APPROVED_TERMS_FILE"
../.venv/bin/python -B -m app.cli.terms_documents \
  --file "$APPROVED_TERMS_FILE" --version "$APPROVED_TERMS_VERSION" \
  --url "$APPROVED_TERMS_URL" --sha256 "$APPROVED_TERMS_SHA256" \
  --approver "$TERMS_APPROVER" \
  --approval-reference "$TERMS_APPROVAL_REFERENCE" \
  --approval-timestamp "$TERMS_APPROVAL_TIMESTAMP" \
  --expected-generation 0

cd ..
HOST=0.0.0.0 PORT=8000 bash scripts/run_backend_remote.sh
ACTIVATE_LOCAL
```

`current` phải là `20261017_0019`; không cần migration thêm hoặc đổi database gốc.
Generation 0 chỉ áp dụng cho bản pristine đã xác minh này; nếu có history mới phải
review lại, không ép generation/stamp. HTTPS server cần phục vụ đúng byte dưới
`text/plain`, UTF-8, không redirect. Publication CLI sẽ từ chối hash/content lỗi.
Nếu checksum hoặc publication thất bại, khối trên dừng trước khi start Backend.
Sau publication database có hash mới hợp lệ; không dùng khối publication này để
restart một database đã có history.

Terminal khác, sau khi Backend đã được cho phép khởi động:

```bash
curl --fail --silent --show-error http://127.0.0.1:8000/health
curl --fail --silent --show-error http://127.0.0.1:8000/api/v1/terms/current
export LOCAL_E2E_MAC_IP="$(ipconfig getifaddr en0)"
cd /private/tmp/Backend-mobile-ui-redesign/mobile
flutter run --dart-define=BASE_URL=http://${LOCAL_E2E_MAC_IP}:8000
```

Kiểm tra URL trong Flutter Settings: URL lưu trong secure storage có thể ưu tiên
hơn `--dart-define`. Đăng ký tài khoản test mới, tự đọc/chấp thuận phiên bản đã
duyệt và nạp ví mô phỏng. Không nhập lịch sử nợ/consent giả cho tài khoản cũ.

Pi chỉ khởi động ở giai đoạn hardware E2E được cho phép riêng, không chạy bây giờ:

```bash
cd ~/smart-vending-v2
BACKEND_BASE_URL=http://<MAC_LAN_IP>:8000 bash scripts/run_pi_gateway.sh
```

Thay `<MAC_LAN_IP>` bằng IP vừa xác minh; kiểm tra `.env` thật trên Pi,
`CABINET_CODE`/`DEVICE_CODE`/key phải khớp cabinet trong bản database này, giữ nguyên
serial/camera/calibration và ledger/outbox. Không copy đè credential, reset queue
hoặc gửi UNLOCK/TARE/CALIBRATE thủ công. Stock physical phải khớp database: bản
copy giữ nguyên stock gốc (ví dụ Nabati ở `CAB-DEMO-001` đang 0), chưa được tự
refill/seed để ép bài test. Session mở và unpaid order cũ cũng giữ nguyên; dùng
test user/cabinet đủ điều kiện sau khi xác minh vận hành.

## Tái lập kiểm thử và tệp thay đổi

Tạo rehearsal mới mà không sửa database nguồn:

```bash
cd /Users/thanhhoa/Documents/Backend
.venv/bin/python -B scripts/rehearse_partial_payment_runtime.py \
  --source /Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db \
  --minimum-wallet-balance 10000
```

Chạy toàn bộ suite migrated-copy hiện tại (server test loopback tự dừng):

```bash
DEBT_REHEARSAL_DIRECTORY=/private/tmp/debt-runtime-rehearsal-cawiej1o \
DATABASE_URL=sqlite:////private/tmp/debt-runtime-rehearsal-cawiej1o/unused-app-guard.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=true AUTO_PAY_ON_FINALIZE=true \
MIN_WALLET_BALANCE_TO_UNLOCK=10000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false DEBT_RUN_FLUTTER_E2E=true PYTHONDONTWRITEBYTECODE=1 \
.venv/bin/python -B -m pytest scripts/runtime_validation -q -ra
```

Thay đổi trong nhiệm vụ này chỉ thuộc tooling/tests/báo cáo:

- `scripts/rehearse_partial_payment_runtime.py`: thêm tham số minimum riêng.
- `scripts/runtime_validation/test_migrated_partial_payment.py`: đọc minimum từ profile.
- `scripts/runtime_validation/test_canonical_e2e_preparation.py`: canonical cart,
  concurrency/recovery/Pi ACK và Flutter loopback trên database đã migration.
- `mobile/test/debt_live_backend_test.dart`: tham số hóa các mức nợ/minimum/top-up,
  giữ default của harness cũ; đồng bộ cùng thay đổi trong worktree UI redesign.
- Báo cáo này. Không sửa payment architecture, app UI, `.env` gốc hoặc database gốc.

Không commit, push, merge, deploy hoặc tương tác hardware. Kết quả automated E2E
không thay thế kiểm chứng cửa/khóa/cân/camera trên thiết bị thật.

Đối chiếu file cuối lượt còn ghi nhận `.DS_Store` thay đổi byte trong thời gian
kiểm tra. Không có bước triển khai nào ghi hoặc tự khôi phục file metadata này;
giữ nguyên trạng thái hiện tại. Database gốc, `.env` và các thay đổi code có sẵn
ngoài phạm vi tooling/test nêu trên giữ nguyên hash.

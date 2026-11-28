# Checklist duyệt và kích hoạt local E2E — đã chuẩn bị DB, chưa kích hoạt

Rà soát ngày 21/10/2026 tại `/Users/thanhhoa/Documents/Backend`, branch
`feat/wallet-balance-guard-realtime`. Bản checklist ban đầu chỉ là kế hoạch. Ở
lượt chuẩn bị tiếp theo đã tạo runtime DB và backup riêng bằng SQLite backup API,
kiểm tra toàn bộ dữ liệu, tạo profile inspection với debt/auto-pay OFF và đọc
`alembic current`. Không publication, migration, runtime startup, HTTP mutation
hoặc hardware. Các bước kích hoạt còn lại chưa được thực hiện.

**DỪNG tại bước phê duyệt:** runtime có 0 approved documents và 0 consent.
Không khởi động Gateway hoặc bật debt/auto-pay cho đến khi có tài liệu được duyệt,
publication đúng byte/hash và người dùng TEST tự chấp thuận. Không chạy lại block
tạo DB ở bước 4: thư mục hiện đã tồn tại và block cố ý từ chối ghi đè.

Đã xác nhận IP Mac `192.168.0.103` trên `en0`; lúc kiểm tra chưa có listener cổng
18000. URL LAN dự kiến là `http://192.168.0.103:18000`; URL cùng Mac là
`http://127.0.0.1:18000`. Kiểm tra lại IP trước buổi test vì DHCP có thể đổi.
Gateway `.env` không tồn tại trong workspace Mac; môi trường Pi thật chưa được
truy cập. Flutter còn mặc định `http://192.168.0.102:8000`; giá trị secure storage
trên thiết bị có thể ưu tiên hơn dart-define, nên chưa thể xác nhận kết nối thực tế.

Artifact lượt chuẩn bị:
`/private/tmp/local-debt-final-setup-7vuj5e5i/` và
`/private/tmp/grab-and-go-local-e2e-20261021/preparation-verification.json`.
Tất cả 33 bảng/81.215 hàng của runtime và backup khớp seed. Hash hai bản copy là
`a4ce820c5fe62d78bd2f53175a7d12490129abd772e49cd5a83b1cb3a936d9e8`.
SQLite backup có thể tạo file với hash vật lý khác seed dù toàn bộ dữ liệu và
schema giống nhau. Không dùng hash seed làm hash kỳ vọng của bản runtime mới.

Đối chiếu atomic/idempotency trong source: settlement không tự commit; finalization
commit order/inventory/wallet/debt/session cùng transaction, lỗi rollback; wallet
lock, final identity và unique debt/order ngăn ghi trùng; top-up và phân bổ trả nợ
giữ cùng transaction và idempotency key. Đã đọc lại XML rehearsal trước đó:
`/private/tmp/debt-runtime-rehearsal-cawiej1o/integration.xml` ghi 20 passed/1 skipped,
gồm concurrent final/recovery, duplicate top-up, REVIEW_REQUIRED không chuyển tiền,
debt uniqueness và thiếu consent. `loopback.xml` ghi 1 passed; Flutter main/redesign
exit 0. **Không chạy lại test thanh toán hoặc tạo evidence TEST trên runtime mới**
vì đang dừng tại legal gate. Đây chưa phải xác minh vận hành hardware.

## 1. Hồ sơ còn thiếu trước phê duyệt

Bản để con người duyệt:
[purchase-and-debt-agreement-v1.0-review.txt](legal/purchase-and-debt-agreement-v1.0-review.txt).
Giữ nguyên bản `-draft.txt` cũ. Bản review mới vẫn **DRAFT — NOT EFFECTIVE**;
chưa phải artifact được phép công bố.

Version review `purchase-debt-v1.0-review`, UTF-8/LF, 10.632 byte, SHA-256:
`f9f5d3feeb3f5401745f7ad75f4ac7633a6259a0673cd52630999836479443a1`.
Hash này chỉ định danh bản review; sau khi điền thông tin/sửa trạng thái cần một
artifact cuối khác với hash được duyệt lại.

| Cần hoàn thiện/xác nhận | Người có trách nhiệm quyết định |
| --- | --- |
| Tên đầy đủ bên vận hành, tư cách/người chịu trách nhiệm | Chủ dự án/người có thẩm quyền |
| Email, điện thoại và địa chỉ liên hệ thực tế | Đơn vị vận hành |
| Điều kiện người tham gia, phạm vi và thời gian thử nghiệm local | Chủ dự án/người duyệt |
| Ngày hiệu lực, mã phiên bản cuối, cách thông báo thay đổi | Người duyệt |
| Kênh, bước xác minh, thời hạn phản hồi khiếu nại và thông báo kết quả | Vận hành/người duyệt |
| Cách sửa giao dịch/nợ sai, người có quyền điều chỉnh, bằng chứng đối chiếu | Vận hành/người duyệt |
| Thời hạn trả nợ, lãi/phí nếu có, xử lý nợ tồn đọng; không suy ra từ cấu hình job | Người duyệt |
| Chỉ ví/nợ mô phỏng, không thu tiền thật; tự động trừ ví và trả nợ từ khoản nạp | Chủ dự án/người duyệt |
| Ngưỡng 10.000 VND và các điều kiện chặn mở tủ khác | Chủ dự án/người duyệt |
| Artifact cuối và SHA-256 được duyệt, URL HTTPS bất biến | Người duyệt + người quản trị host |
| Danh tính/thẩm quyền người duyệt, hồ sơ tham chiếu và timestamp có timezone | Người duyệt thực tế |

Không tự điền các chỗ trống bằng thông tin mẫu. Không có quyết định ở hàng nào
thì ghi nhận còn thiếu, chưa công bố. Quy trình này là chuẩn bị kỹ thuật cho duyệt
con người, không kết luận văn bản đã đáp ứng mọi yêu cầu pháp lý. Privacy/account
Terms và AI research vẫn riêng, không suy ra đồng ý từ các lựa chọn đó.

## 2. Registry và publication đã kiểm tra

- `TermsDocumentService`: `utf8-plain-text-v1`, 1–1.048.576 byte, UTF-8 chính xác,
  không BOM/CR/NUL; SHA-256 trên byte, không normalize hay render lại nội dung.
- HTTPS với certificate verification mặc định, không credential/fragment trong
  URL, timeout 5 giây, không redirect, không dùng proxy env. Nội dung phải là
  `text/plain`; nên gửi rõ `charset=utf-8`. Kiểm tra từ cả Mac và Flutter.
- `terms_documents`: DRAFT → APPROVED → SUPERSEDED; một bản current, generation
  compare-and-swap; snapshot đã publication không được sửa/xóa. Migration `0019`
  không seed legal approval hoặc consent.
- `app.cli.terms_documents`: kiểm tra file/hash, yêu cầu approval metadata và
  `--expected-generation`, fetch HTTPS và commit publication atomically. Đây là
  **lệnh công bố**, không phải lệnh lưu nháp. CLI kiểm tra cấu trúc hồ sơ, không
  tự xác minh thẩm quyền/phê duyệt pháp lý hoặc cấm chữ DRAFT trong nội dung.
  Vì vậy tuyệt đối không đưa file review/draft hoặc metadata TEST vào CLI.
- Consent: explicit checkbox + submit, current version/hash; Backend kiểm tra
  snapshot lẫn nội dung HTTPS rồi recheck policy dưới lock. Evidence owner-scoped,
  append-only, server timestamp; replay giữ bản ghi cũ. Legacy acceptance/config
  URL/hash không tự trở thành approval. Không chèn consent qua SQL.
- Guard unlock, pending authorization và finalize/recovery kiểm tra current
  consent khi bật debt. Không xoay terms khi đang có phiên mua; có thể làm checkout
  dừng chờ chấp thuận mới. Không đổi logic này trong lượt chuẩn bị.

Nguồn: `backend/app/services/terms_document_service.py`,
`terms_acceptance_service.py`, `backend/app/cli/terms_documents.py`,
`backend/migrations/versions/20261017_0019_verified_terms.py` và Flutter
`verified_terms_content.dart`, `terms_consent.dart`, `terms_screen.dart`.

## 3. Database và cấu hình được xác minh read-only

| Vai trò | File / trạng thái |
| --- | --- |
| Gốc — không dùng cho activation | `/Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db`, revision `20261008_0015` |
| Seed đã migration — giữ pristine | `/private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db`, revision `20261017_0019` |
| **Đích runtime dev đã tạo** | **`/private/tmp/grab-and-go-local-e2e-20261021/runtime.db` — `0019 (head)`, chưa kích hoạt** |
| Backup trước activation đã tạo | `/private/tmp/grab-and-go-local-e2e-20261021/before-activation.db` — mode 0400 |
| Profile kiểm tra, không phải activation | `/private/tmp/grab-and-go-local-e2e-20261021/inspection.env` — debt=false, auto-pay=false |

Gốc và seed đều integrity `ok`, không có FK violations; 21 products, 10 inventory
lines, 5 wallets, 153 sessions, 16 orders. Seed có 0 documents, 0 consent, generation
0/current NULL. Hash gốc:
`720f193ea69befd5f2e704146aea6819c402b79c817736f10f2912ede4070541`.
Hash seed:
`2da401394fd6129175c738e31c27b738f54297358a9c2224fcee7950b5bce7f4`.

Root `.env` hiện: debt=false, auto-pay=true, minimum=10000, job=false,
auto-create=false, Redis=false. DATABASE_URL tương đối `sqlite:///./smart_vending_demo.db`;
launcher cd vào `backend/` nên trỏ DB gốc. **Không dùng launcher mặc định mà thiếu
DATABASE_URL tuyệt đối của bản copy.** Không sửa `.env` gốc.

Seed vẫn có 1 session `unlocked` và 1 order `confirmed/unpaid` lịch sử. Không xóa,
reset hoặc tự hủy chúng. Dùng user/cabinet TEST riêng; kiểm tra không có session
đang mở hoặc đơn chưa thanh toán trên chính actor TEST. `CAB-DEMO-001` có Nabati=0,
không đủ giỏ mẫu. `CAB-DEMO-002` có Pepsi=2, Pocky=3, Nabati=3 nhưng chưa xác minh
đó là tủ vật lý dự định dùng. Người vận hành phải xác nhận QR/device/cabinet,
tồn kho, giá và credential trước hardware E2E; không đổi mapping để né blocker.

Các đường dẫn `/private/tmp` có thể bị dọn; trước thử nghiệm cần lưu backup/log
vào nơi riêng tư bền vững do người vận hành chọn. Không coi file tmp là backup lâu dài.

## 4. Tạo bản dev riêng và kiểm tra migration — đã hoàn tất phần copy/current

Chỉ thực hiện sau khi xác nhận database đích và thời điểm không có tiến trình dùng
seed. Block tạo mới fail nếu thư mục đã tồn tại; không ghi đè runtime/backup cũ.
Block dưới lưu lại quy trình tái lập. Runtime hiện đã tạo; chỉ chạy lại phần
`alembic current` nếu cần kiểm tra. Không chạy migration chỉ để lặp bước đã đạt head.

```bash
cd /Users/thanhhoa/Documents/Backend
export E2E_DIR=/private/tmp/grab-and-go-local-e2e-20261021
export DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db
export AUTO_CREATE_TABLES=false
export DEBT_SETTLEMENT_ENABLED=false
export AUTO_PAY_ON_FINALIZE=false
export DEBT_PROCESSING_JOB_ENABLED=false
export MIN_WALLET_BALANCE_TO_UNLOCK=10000
export REDIS_ENABLED=false

.venv/bin/python -B - <<'PY'
from pathlib import Path
import hashlib, os, sqlite3
seed = Path('/private/tmp/debt-runtime-rehearsal-cawiej1o/migrated-copy.db')
expected = '2da401394fd6129175c738e31c27b738f54297358a9c2224fcee7950b5bce7f4'
assert hashlib.sha256(seed.read_bytes()).hexdigest() == expected
folder = Path(os.environ['E2E_DIR'])
assert folder == Path('/private/tmp/grab-and-go-local-e2e-20261021')
assert os.environ['DATABASE_URL'] == f'sqlite:///{folder / "runtime.db"}'
with sqlite3.connect(seed.as_uri() + '?mode=ro', uri=True) as source:
    assert source.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '20261017_0019'
    assert source.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    assert source.execute('PRAGMA foreign_key_check').fetchall() == []
    folder.mkdir(mode=0o700, exist_ok=False)
    for name in ('before-activation.db', 'runtime.db'):
        target = folder / name
        with sqlite3.connect(target) as destination:
            source.backup(destination)
            assert destination.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            assert destination.execute('PRAGMA foreign_key_check').fetchall() == []
        target.chmod(0o400 if name == 'before-activation.db' else 0o600)
assert hashlib.sha256(seed.read_bytes()).hexdigest() == expected
print('Created isolated runtime + pre-activation backup; source unchanged')
PY

cd backend
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
../.venv/bin/python -m alembic current
# Seed đã ở 0019; lệnh này chỉ nên là no-op trên bản copy đã xác nhận.
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
../.venv/bin/python -m alembic upgrade head
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
../.venv/bin/python -m alembic current
```

`0016–0019` đã rehearsal trước đó; không apply lên DB gốc. Nếu dùng seed `0015`
khác thì cần rehearsal mới và so sánh toàn bộ dữ liệu/schema trước khi chọn nó.
Không chạy autogenerate để tự sửa 23 nhóm schema drift lịch sử. Nếu revision khác
`0019` hoặc phát sinh lỗi/khác biệt ngoài dự kiến: dừng, giữ artifact và log.

## 5. Artifact đã duyệt và công bố — chưa được phép chạy hiện tại

Hoàn thiện các trường thiếu, tạo artifact cuối riêng và có hồ sơ phê duyệt đúng
byte/hash. Giữ nguyên cả draft và review. Sau khi được phép công bố, host HTTPS
bất biến; không chuyển sang HTTP, `curl -k`, redirect hoặc bỏ hash để vượt lỗi.

```bash
# Điền từ hồ sơ thực tế; không lấy giá trị TEST hoặc file -review/-draft.
export APPROVED_FILE='/absolute/path/to/actually-approved-artifact.txt'
export APPROVED_VERSION='VERSION_FROM_ACTUAL_APPROVAL'
export APPROVED_HTTPS_URL='https://YOUR_APPROVED_HOST/IMMUTABLE_FILE.txt'
export APPROVED_SHA256='ACTUAL_APPROVED_64_HEX_DIGEST'
export ACTUAL_APPROVER='ACTUAL_AUTHORIZED_APPROVER'
export ACTUAL_APPROVAL_REFERENCE='ACTUAL_APPROVAL_RECORD'
export ACTUAL_APPROVAL_TIMESTAMP='ACTUAL_ISO8601_TIMESTAMP_WITH_TIMEZONE'
# Seed hiện generation=0; đọc lại đúng runtime DB trước khi quyết định giá trị.
export CURRENT_GENERATION='VALUE_READ_FROM_CONFIRMED_RUNTIME_DB'

cd /Users/thanhhoa/Documents/Backend/backend
../.venv/bin/python -B - <<'PY'
import os
from pathlib import Path
from app.services.terms_document_service import content_hash, fetch_document
body = Path(os.environ['APPROVED_FILE']).read_bytes()
expected = os.environ['APPROVED_SHA256']
assert content_hash(body) == expected
assert fetch_document(os.environ['APPROVED_HTTPS_URL']) == body
print('HTTPS content matches the supplied approved artifact exactly')
PY

# Đọc generation từ đúng database copy, không từ `.env` fallback.
../.venv/bin/python -B - <<'PY'
import os, sqlite3
from pathlib import Path
p = Path('/private/tmp/grab-and-go-local-e2e-20261021/runtime.db')
assert os.environ['DATABASE_URL'] == f'sqlite:///{p}'
with sqlite3.connect(p.as_uri()+'?mode=ro', uri=True) as db:
    print(db.execute('SELECT generation,current_document_id FROM terms_policy_state WHERE id=1').fetchone())
PY

# Sau khi tự xác nhận generation và mọi approval input:
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=false AUTO_PAY_ON_FINALIZE=false \
DEBT_PROCESSING_JOB_ENABLED=false \
../.venv/bin/python -B -m app.cli.terms_documents \
  --file "${APPROVED_FILE:?}" --version "${APPROVED_VERSION:?}" \
  --url "${APPROVED_HTTPS_URL:?}" --sha256 "${APPROVED_SHA256:?}" \
  --approver "${ACTUAL_APPROVER:?}" \
  --approval-reference "${ACTUAL_APPROVAL_REFERENCE:?}" \
  --approval-timestamp "${ACTUAL_APPROVAL_TIMESTAMP:?}" \
  --expected-generation "${CURRENT_GENERATION:?}"
```

Các giá trị chữ hoa trên cố ý chưa hợp lệ; không thay bằng dữ liệu bịa. Chỉ có
hash đúng không chứng minh tài liệu được duyệt. Không chạy publication giữa phiên.

## 6. Backend, Flutter và chấp thuận thực tế

Trước tiên có thể xem UI bằng Backend debt OFF/auto-pay OFF (giữ các export ở bước
4), không Pi kết nối. Cổng 18000 tách khỏi backend mặc định 8000:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=false AUTO_PAY_ON_FINALIZE=false \
MIN_WALLET_BALANCE_TO_UNLOCK=10000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false \
../.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 18000 --workers 1
```

Terminal khác:

```bash
curl --fail http://127.0.0.1:18000/health
curl --fail http://127.0.0.1:18000/api/v1/terms/current
cd /Users/thanhhoa/Documents/Backend/mobile
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
```

Nếu Flutter đã lưu URL, Edit Backend tại login và đặt đúng URL; giá trị lưu có
thể ưu tiên hơn dart-define. Test user tự đăng ký/đăng nhập, đọc nguyên văn, tự chọn
checkbox và gửi chấp thuận. Kiểm tra owner `/api/v1/terms/acceptance` và
`/api/v1/terms/history`; URL/version/hash đúng publication, timestamp từ server.
Không tự gọi POST consent thay người dùng. Nếu không có approved_document hoặc
hash/HTTPS lỗi, phải dừng thu consent; login/top-up vẫn không bị khóa.

Sau khi được phép kích hoạt dev, dừng Backend bằng Ctrl-C; xác nhận không có
session hoạt động của nhóm TEST rồi khởi động lại với flags tường minh bên dưới.
Không dùng `--reload`/nhiều worker cho lượt E2E này. Với Pi/điện thoại cùng LAN,
chọn host 0.0.0.0; chỉ Mac thì có thể giữ 127.0.0.1.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=true AUTO_PAY_ON_FINALIZE=true \
MIN_WALLET_BALANCE_TO_UNLOCK=10000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false ../.venv/bin/python -m uvicorn main:app \
  --host 0.0.0.0 --port 18000 --workers 1
```

Xác nhận process dùng đúng absolute DB/config; `/health` chỉ báo uptime, không
xác nhận debt flags hay DB. Đối chiếu `/terms/current` và `/debts/summary` bằng
chính user TEST: debt enabled, minimum_balance=10000, terms_accepted=true.

## 7. Raspberry Pi Gateway — chỉ sau phê duyệt hardware riêng

Chưa xác minh repo path/IP/credentials thực tế trên Pi từ Mac. Điền `PI_REPO`,
`MAC_LAN_IP` và device/cabinet TEST thực tế; không dùng key demo hoặc tủ đang có
phiên lịch sử. Kiểm tra firmware hỗ trợ FINAL/SAMPLE_SEQ/AFTER_CLOSE, MC-38,
khóa, calibration/NVS và model/shelf config hiện có. Không flash/tare/calibrate
trong checklist phần mềm. Không bật AI preview cho lượt này.

`scripts/run_pi_gateway.sh` cần `edge/pi_gateway/.env` có sẵn, chọn `.venv` rồi
`.venv313`, cd vào Gateway và chạy `app.py`. Nó **không có chế độ dry-run** và sẽ
khởi tạo UART/camera, polling unlock và durable outbox; không chạy để chỉ xem config.
Trước khi chuyển backend cần dừng Gateway cũ khi phiên đã an toàn, sao lưu queue
và ledger nhất quán bằng SQLite backup API, giữ mọi pending event để xử lý với
backend gốc. Không redirect queue cũ sang DB TEST hoặc bỏ mất pending evidence.

Sau khi được phép dùng hardware, dùng durable store mới cho lượt TEST; cả ledger
và queue cùng đường dẫn. Không chạy merge/erase store cũ trong bước này:

```bash
# Chỉ chạy TRÊN PI sau phê duyệt hardware; điền giá trị thực tế.
cd "${PI_REPO:?}"
export PI_E2E_STORE_DIR="${PI_E2E_STORE_DIR:?}"
mkdir -m 700 "$PI_E2E_STORE_DIR"
BACKEND_BASE_URL="http://${MAC_LAN_IP:?}:18000" \
DEVICE_CODE="${TEST_DEVICE_CODE:?}" DEVICE_KEY="${TEST_DEVICE_KEY:?}" \
CABINET_CODE="${TEST_CABINET_CODE:?}" CABINET_ID="${TEST_CABINET_ID:?}" \
EVENT_LEDGER_DB_PATH="$PI_E2E_STORE_DIR/store.db" \
PI_QUEUE_DB_PATH="$PI_E2E_STORE_DIR/store.db" \
LOCK_CLOSE_IS_DOOR_CLOSE=false BLOCK_FINALIZE_ON_UNCERTAIN=true \
BACKGROUND_SYNC_ENABLED=true AI_PREVIEW_ENABLED=false \
bash scripts/run_pi_gateway.sh
```

Không đổi sensor-fusion, weights/calibration, camera mapping hoặc freshness
threshold để làm checkout pass. Flutter trên điện thoại dùng
`flutter run -d "${FLUTTER_DEVICE_ID:?}" --dart-define="BASE_URL=http://${MAC_LAN_IP:?}:18000"`;
đặt Edit Backend cùng URL. IP thực tế phải do người vận hành xác nhận lúc test.
Backend HTTP LAN dành cho local dev; publication tài liệu vẫn bắt buộc HTTPS.

## 8. Kịch bản E2E và tiêu chí đạt

Chuẩn bị user TEST mới ví 0, nợ 0, không có unpaid order/active session; cabinet
TEST đủ hàng và mapping phần cứng đã xác nhận. User tự chấp thuận current approved
terms trước yêu cầu unlock. Chỉ top-up mô phỏng qua Flutter, không sửa SQL balance.

| Bước | Kết quả phải quan sát từ Backend và Flutter |
| --- | --- |
| Nạp mô phỏng 50.000 VND | Ví 50.000, nợ 0, current consent hợp lệ |
| Quét QR, mở cửa hợp lệ | Session đúng user/cabinet; physical open trong phiên được phép |
| Lấy Pepsi + Pocky + 2 Nabati | 15.000 + 30.000 + 2×10.000 = 65.000; cảnh báo là dự kiến |
| Đóng cửa và khóa an toàn | Final evidence đủ/đúng, mẫu fresh sau physical close; chưa có proof thì không debit |
| Backend xác minh SESSION_FINAL | Một PURCHASE 50.000; ví 0; một debt 15.000; order partially_paid; session completed |
| Pi nhận ACK/Flutter nhận receipt | ack_state=COMPLETED, settlement_state=SETTLED_WITH_DEBT; hiển thị tiền đã trả và nợ đúng |
| Thử unlock khi còn nợ | Bị từ chối; không mở khóa vật lý |
| Nạp mô phỏng 25.000 VND | Trả nợ 15.000 trước; debt=0, order paid, ví còn 10.000 |
| Unlock kế tiếp | Đủ điều kiện tài chính và consent; allowed nếu mọi guard/tủ/physical precondition khác đều đạt |

Không tự tạo SESSION_FINAL hoặc giả door events vào runtime để vượt lỗi hardware.
Nếu REVIEW_REQUIRED: ví phải vẫn 50.000, không có debt/debit mới; giữ log/evidence,
giải quyết nguyên nhân thay vì bypass. Gửi lại final cùng identity hoặc retry top-up
cùng Idempotency-Key phải trả cùng kết quả, không trừ/nợ/trả nợ trùng. Reconnect/restart
phải phục hồi receipt đúng. Không lặp thao tác nạp bằng nút mới nếu chưa rõ request
trước đã commit hay chưa. Kiểm thử lỗi/retry cưỡng bức bằng harness trước hardware.

Các GET owner-scoped dùng để đối chiếu, không chứa lệnh unlock/payment:

```bash
export E2E_API=http://127.0.0.1:18000/api/v1
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/terms/acceptance"
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/terms/history"
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/debts/summary"
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/debts"
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/debts/repayments"
curl --fail -H "Authorization: Bearer ${TEST_USER_TOKEN:?}" "$E2E_API/wallets/users/${TEST_USER_ID:?}"
```

## 9. Rollback an toàn

1. Trước hardware: dừng Flutter/Backend bằng Ctrl-C, chưa khởi động Gateway.
   Sau khi hardware đã được phép: ngừng yêu cầu mua mới, chờ phiên hiện tại đóng/
   khóa an toàn và flush ACK/outbox. Nếu lỗi khi cửa mở, xử lý theo quy trình an
   toàn vận hành; không tắt thiết bị/ép trạng thái hoặc bỏ proof để rollback.
2. Dừng Gateway TEST và Backend TEST có kiểm soát. Giữ runtime, ledger/queue,
   transaction history, consent và logs. Không sửa row/delete/downgrade `0019` khi
   đã có publication/evidence. Tắt debt flag không đảo ngược các khoản đã commit.
3. Nếu chỉ cần tạm khóa tính năng, restart cùng database runtime với flags dưới;
   không Pi polling. Những đơn chưa trả/nợ cũ vẫn có thể chặn mua như logic hiện có.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
DATABASE_URL=sqlite:////private/tmp/grab-and-go-local-e2e-20261021/runtime.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=false AUTO_PAY_ON_FINALIZE=false \
MIN_WALLET_BALANCE_TO_UNLOCK=10000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false ../.venv/bin/python -m uvicorn main:app \
  --host 127.0.0.1 --port 18000 --workers 1
```

4. Để quay về trạng thái trước activation, không ghi đè DB đã có evidence. Sau
   khi dừng tiến trình, tạo **file mới** từ backup bằng lệnh dưới; giữ runtime đã
   test để đối chiếu. Bản phục hồi không có publication/consent đã tạo sau backup:
   không coi user đã chấp thuận trên bản mới, phải thực hiện lại quy trình thật.

```bash
cd /Users/thanhhoa/Documents/Backend
.venv/bin/python -B - <<'PY'
from pathlib import Path
import os, sqlite3
folder = Path('/private/tmp/grab-and-go-local-e2e-20261021')
backup = folder / 'before-activation.db'
restored = folder / 'rollback-restored.db'
with sqlite3.connect(backup.as_uri()+'?mode=ro', uri=True) as source:
    assert source.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    descriptor = os.open(restored, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with sqlite3.connect(restored) as target:
        source.backup(target)
        assert target.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert target.execute('PRAGMA foreign_key_check').fetchall() == []
print('New rollback copy:', restored)
PY
```

Muốn mở bản phục hồi chỉ để kiểm tra, dùng startup debt OFF/auto-pay OFF ở trên và
đổi DATABASE_URL thành
`sqlite:////private/tmp/grab-and-go-local-e2e-20261021/rollback-restored.db`.
Không reconnect Gateway/restore queue gốc sang bản TEST. Chuyển lại backend/Pi cũ
cần xác minh URL, credentials và xử lý pending evidence riêng; không tự khởi động
DB gốc hoặc phát lại event sang database khác.

## 10. Validation của lượt chuẩn bị này

Chỉ tài liệu được thêm. Read-only integrity/FK/count/hash của DB gốc và seed đạt;
registry seed vẫn rỗng. Lệnh shell trong checklist được kiểm tra cú pháp, Python
heredoc được compile không execute. Không thể xác nhận DNS/TLS host chưa được
cung cấp, thẩm quyền phê duyệt, thiết lập thật trên Pi hay hành vi hardware.

Kết quả test consent/registry và kiểm tra bảo toàn của lượt này được ghi riêng
trong `/private/tmp/purchase-approval-prep-vuhyjc8r/`: **41 passed, 26 skipped**
(`test_verified_terms.py`, `test_purchase_agreement_draft.py`); PostgreSQL chưa
có DB disposable nên skipped. Các ca SQLite có concurrent publication/consent,
version rotation, replay, hash, history và draft isolation đều đạt. Chín block
Bash đã qua `bash -n`, bốn Python heredoc đã compile mà không execute. Không lấy
test fixtures làm approval. Kết quả full Flutter
ở lượt triển khai trước là 118 passed/1 skipped; không coi đó là lần chạy mới ở
lượt tài liệu này. Hướng dẫn này không tự cấp quyền chạy phần hardware.

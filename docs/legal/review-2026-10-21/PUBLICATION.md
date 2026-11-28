# Lệnh publication và xác minh cho database local 0020

Bản cập nhật academic demo 22/10/2026: đọc thêm
[hướng dẫn academic](academic-demo-2026-10-22/LOCAL-PUBLICATION.md) và bộ review
cùng thư mục. Lựa chọn demo không phải phê duyệt artifact hoặc cho phép publication.

Tài liệu đi cùng [REVIEW.md](REVIEW.md) và
[hướng dẫn khôi phục đăng ký](../../registration-legal-local-recovery.md).
Các lệnh dưới đây **chưa được chạy để xuất bản**. Không có lệnh bật debt payments.

## Bước 1 — Xác nhận môi trường, chỉ đọc

Tại terminal riêng, từ repository chính:

```bash
cd /Users/thanhhoa/Documents/Backend
export REPO_ROOT=/Users/thanhhoa/Documents/Backend
export LOCAL_LEGAL_DB=/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
export DATABASE_URL=sqlite:////private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
export AUTO_CREATE_TABLES=false
export DEBT_SETTLEMENT_ENABLED=false
export AUTO_PAY_ON_FINALIZE=false
export MIN_WALLET_BALANCE_TO_UNLOCK=10000
export DEBT_PROCESSING_JOB_ENABLED=false
export REDIS_ENABLED=false

.venv/bin/python - <<'PY'
from pathlib import Path
from contextlib import closing
import os, sqlite3
expected = Path('/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db')
target = Path(os.environ['LOCAL_LEGAL_DB']).resolve(strict=True)
assert target == expected, 'Sai database local được phép dùng'
assert os.environ['DATABASE_URL'] == f'sqlite:///{expected}'
with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as db:
    assert db.execute('SELECT version_num FROM alembic_version').fetchone() == ('20261019_0020',)
    assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    print('account generation:', db.execute('SELECT generation FROM account_policy WHERE id=1').fetchone()[0])
    print('purchase generation:', db.execute('SELECT generation FROM terms_policy_state WHERE id=1').fetchone()[0])
    for table in ('account_documents', 'account_consent_events', 'terms_documents', 'terms_consent_evidence'):
        print(table, db.execute('SELECT count(*) FROM ' + table).fetchone()[0])
print('Đúng database 0020; chỉ đọc, không migration hoặc publication.')
PY
```

Lần chuẩn bị 21/10/2026: hai generation đều 0; bốn bảng legal/evidence đều trống.
Đọc lại trước publication, không dựa vào số cũ nếu có người khác đã cập nhật.
Không cần migrate; không dùng `backend/smart_vending_demo.db` hoặc bản runtime 0019.

## Bước 2 — Chốt hồ sơ và cho phép publication: DỪNG tại đây

Phải hoàn tất owner-inputs, release candidates và approval thật theo REVIEW.md.
Những file review/JSON template hiện tại cố ý chưa đủ để publication.

Sau khi được phép, người vận hành mới đưa **artifact đã duyệt** lên host HTTPS
bất biến. Chưa biết nhà cung cấp/tên miền nên chưa thể đưa lệnh upload cụ thể;
không tự chọn host hoặc công bố tài liệu thay chủ dự án. Khi bạn cung cấp host,
cần bổ sung lệnh upload và kiểm tra header theo đúng dịch vụ đó.

Host phải phục vụ đúng byte: `Content-Type: text/plain; charset=utf-8`, certificate
được Mac/điện thoại tin cậy, không redirect. Không normalize, đổi newline, thêm
BOM, chuyển thành HTML hoặc ghi đè URL một phiên bản cũ. Không dùng `curl -k`.
Nếu URL chứa dữ liệu cá nhân trong path/query, cần đổi cách đặt URL trước khi duyệt.

Chỉ sau bước này mới chuẩn bị các biến bằng thông tin thực, không dùng chuỗi ví dụ:

| Biến | Giá trị phải lấy từ đâu |
| --- | --- |
| `ACCOUNT_MANIFEST` | File `account-publication.json` thật, dựa trên template trong thư mục này; paths tương đối manifest |
| `ACCOUNT_APPROVER`, `ACCOUNT_APPROVAL_REFERENCE`, `ACCOUNT_APPROVAL_TIMESTAMP` | Hồ sơ duyệt account thật; timestamp ISO-8601 có timezone |
| `PURCHASE_FILE`, `PURCHASE_VERSION`, `PURCHASE_HTTPS_URL`, `PURCHASE_SHA256` | Artifact và hash purchase đã được duyệt, URL/version cuối |
| `PURCHASE_APPROVER`, `PURCHASE_APPROVAL_REFERENCE`, `PURCHASE_APPROVAL_TIMESTAMP` | Hồ sơ duyệt purchase thật, có timezone |
| `ACCOUNT_GENERATION`, `PURCHASE_GENERATION` | Kết quả đọc policy mới nhất; hiện tại đều 0 |

Đường dẫn dự kiến cho manifest thật:
`/Users/thanhhoa/Documents/Backend/docs/legal/review-2026-10-21/account-publication.json`.
Không tự tạo file đó từ hash mới tính rồi coi là đã được duyệt; đối chiếu hồ sơ
duyệt độc lập của Terms, summary và Privacy. Các biến có `:?` bên dưới làm lệnh
dừng khi thiếu thông tin.

## Bước 3 — Xác minh HTTPS/hash, chỉ đọc sau khi được phép publish host

Mở terminal đã có biến môi trường ở bước 1 và các biến thực trong bảng bước 2:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv/bin/python - <<'PY'
from pathlib import Path
import os
from app.cli.account_documents import load_bundle
from app.services.account_consent_service import is_draft_labelled
from app.services.terms_document_service import content_hash, fetch_document

bundle = load_bundle(Path(os.environ['ACCOUNT_MANIFEST']))
for purpose, entry in bundle.items():
    hosted = fetch_document(entry['document_url'])
    assert hosted == entry['body'], f'{purpose}: HTTPS khác artifact đã duyệt'
    print(purpose, entry['version'], content_hash(hosted))
    if entry['summary'] is not None:
        print('summary', content_hash(entry['summary']))
purchase = Path(os.environ['PURCHASE_FILE']).read_bytes()
assert not is_draft_labelled(purchase), 'Không được dùng purchase DRAFT/review'
assert content_hash(purchase) == os.environ['PURCHASE_SHA256']
assert fetch_document(os.environ['PURCHASE_HTTPS_URL']) == purchase
print('purchase', os.environ['PURCHASE_VERSION'], content_hash(purchase))
print('Đạt kiểm tra kỹ thuật; không tạo approval hoặc consent.')
PY
```

`fetch_document` giữ nguyên kiểm tra HTTPS/TLS, không redirect, `text/plain`, UTF-8
và giới hạn dung lượng của code hiện tại. Summary không có URL riêng bắt buộc trong
kiến trúc này: nó được duyệt/hash cùng Terms và phục vụ qua account API. Nếu công bố
summary lên HTTPS riêng thì cũng phải đối chiếu đúng byte/hash.
Kiểm tra URL trên điện thoại nữa; Mac tin certificate không đồng nghĩa điện thoại
đã tin. Không dùng proxy/certificate exception để bỏ kiểm tra.

## Bước 4 — Dừng Backend và backup 0020 mới, chưa sửa nguồn

Chỉ sau khi được cho phép chuyển sang publication: Ctrl+C tại đúng terminal
Backend của bản local này; không kill tiến trình khác. Không có phiên E2E đang mở.
Tạo backup mới tại thời điểm publication, không dùng lại backup 0019 làm backup
0020 và không ghi đè file cũ:

```bash
cd /Users/thanhhoa/Documents/Backend
.venv/bin/python - <<'PY'
from pathlib import Path
from contextlib import closing
import os, sqlite3, tempfile, hashlib
expected = Path('/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db')
target = Path(os.environ['LOCAL_LEGAL_DB']).resolve(strict=True)
assert target == expected
assert os.environ['DATABASE_URL'] == f'sqlite:///{expected}'
fd, name = tempfile.mkstemp(prefix='before-legal-publication-0020-', suffix='.db', dir=target.parent)
os.close(fd)
backup = Path(name)
with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as source:
    assert source.execute('SELECT version_num FROM alembic_version').fetchone() == ('20261019_0020',)
    with closing(sqlite3.connect(backup)) as destination:
        source.backup(destination)
        assert destination.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert destination.execute('PRAGMA foreign_key_check').fetchall() == []
backup.chmod(0o400)
print('BACKUP:', backup)
print('SHA256:', hashlib.sha256(backup.read_bytes()).hexdigest())
PY
```

Giữ bản sao backup/hồ sơ ở nơi riêng tư bền vững; `/private/tmp` có thể bị dọn.

## Bước 5 — Ghi publication vào registry: chỉ chạy sau approval thật

**Hai CLI này thay đổi database, không phải dry-run.** Account CLI làm policy
đăng ký có hiệu lực ngay khi commit, dù readiness flag trước đó OFF. Nó không đọc
ngày trong Markdown để lên lịch activation. Chỉ chạy vào thời điểm được duyệt,
với artifact có ngày hiệu lực phù hợp. Purchase CLI là policy riêng.

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv/bin/python -m app.cli.account_documents \
  --manifest "${ACCOUNT_MANIFEST:?manifest account đã duyệt}" \
  --approver "${ACCOUNT_APPROVER:?người duyệt thật}" \
  --approval-reference "${ACCOUNT_APPROVAL_REFERENCE:?hồ sơ duyệt account}" \
  --approval-timestamp "${ACCOUNT_APPROVAL_TIMESTAMP:?thời điểm duyệt thật có timezone}" \
  --expected-generation "${ACCOUNT_GENERATION:?generation account vừa đọc}"
```

Lần đầu generation 0 → 1. Nếu lỗi hash/HTTPS/generation, dừng và điều tra;
không tắt kiểm tra, sửa approval metadata, reset policy hoặc tăng generation bằng SQL.
Account publication atomically bao gồm Terms + summary + Privacy.

```bash
../.venv/bin/python -m app.cli.terms_documents \
  --file "${PURCHASE_FILE:?artifact purchase cuối đã duyệt}" \
  --version "${PURCHASE_VERSION:?phiên bản purchase đã duyệt}" \
  --url "${PURCHASE_HTTPS_URL:?URL HTTPS bất biến}" \
  --sha256 "${PURCHASE_SHA256:?hash trong hồ sơ duyệt}" \
  --approver "${PURCHASE_APPROVER:?người duyệt thật}" \
  --approval-reference "${PURCHASE_APPROVAL_REFERENCE:?hồ sơ duyệt purchase}" \
  --approval-timestamp "${PURCHASE_APPROVAL_TIMESTAMP:?thời điểm duyệt thật có timezone}" \
  --expected-generation "${PURCHASE_GENERATION:?generation purchase vừa đọc}"
```

Purchase CLI không chặn chữ DRAFT như account CLI; bước 3 đã kiểm tra bổ sung.
Hai policy không commit chung transaction. Nếu account thành công nhưng purchase
thất bại, account vẫn đã được công bố; không chạy lại cả hai hoặc xóa history.
Chỉ sửa nguyên nhân và tiếp tục policy chưa thành công theo generation thực tế.
Không đổi `PURCHASE_TERMS_VERSION` để giả lập approval; approved registry mới là nguồn hiện hành.

Ngay sau publication, trước khi cho người dùng tự chấp thuận, đọc lại counts
`account_consent_events` và `terms_consent_evidence`: publication tự nó không được
tạo consent. Nếu baseline ban đầu là 0 thì vẫn phải là 0.

## Bước 6 — Chạy Backend 18000, debt và auto-pay vẫn OFF

Sau publication được phép và kiểm tra thành công:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/approval-required.env
set +a
../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 18000 --workers 1
```

Profile phải giữ `DEBT_SETTLEMENT_ENABLED=false`, `AUTO_PAY_ON_FINALIZE=false`,
`DEBT_PROCESSING_JOB_ENABLED=false`, `AUTO_CREATE_TABLES=false`, minimum 10000,
`REGISTRATION_CONSENT_ENABLED=true`, preview false. Không sửa `.env` gốc.

Terminal khác, vẫn có manifest và các biến approval/version/hash thực:

```bash
cd /Users/thanhhoa/Documents/Backend
.venv/bin/python - <<'PY'
import hashlib, json, os, urllib.request
from pathlib import Path
manifest = json.loads(Path(os.environ['ACCOUNT_MANIFEST']).read_text())
def get(path):
    with urllib.request.urlopen('http://127.0.0.1:18000/api/v1/' + path, timeout=5) as response:
        return json.load(response)
account = get('account-terms/registration')
assert account['mode'] == 'active' and account['registration_required'] is True
assert account['generation'] == int(os.environ['ACCOUNT_GENERATION']) + 1
for purpose in ('terms', 'privacy'):
    document = account['documents'][purpose]
    assert document['status'] == 'APPROVED'
    assert document['version'] == manifest[purpose]['version']
    assert document['document_sha256'] == manifest[purpose]['sha256']
    assert hashlib.sha256(document['content'].encode('utf-8')).hexdigest() == manifest[purpose]['sha256']
    assert document['document_url'] == manifest[purpose]['url']
assert account['documents']['summary']['document_sha256'] == manifest['terms']['summary_sha256']
assert hashlib.sha256(account['documents']['summary']['content'].encode('utf-8')).hexdigest() == manifest['terms']['summary_sha256']
purchase = get('terms/current')
assert purchase['debt_settlement_enabled'] is False
assert purchase['acceptance_required_for_purchase'] is False
assert purchase['generation'] == int(os.environ['PURCHASE_GENERATION']) + 1
assert purchase['approved_document']['terms_version'] == os.environ['PURCHASE_VERSION']
assert purchase['approved_document']['document_sha256'] == os.environ['PURCHASE_SHA256']
assert purchase['approved_document']['document_url'] == os.environ['PURCHASE_HTTPS_URL']
print('Account và purchase API đúng publication; debt vẫn OFF.')
PY
```

Đối chiếu thêm flags ở terminal startup; API purchase không trả riêng flag auto-pay.
Nếu API còn DRAFT/404/version cũ, kiểm tra đúng tiến trình, branch, database và URL
trước; không đổi hash hoặc cho checkbox bỏ qua xác minh.

## Bước 7 — Người thử nghiệm tự đọc và chấp thuận trong Flutter

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
```

Điện thoại: chạy `ipconfig getifaddr en0`, rồi dùng chính IP đó và port 18000;
kiểm tra URL đã lưu trong app vì nó ưu tiên hơn dart-define. Không hard-code lại IP cũ.

Người dùng tự mở toàn văn Terms, Privacy và purchase; kiểm tra phiên bản; các ô
ban đầu không tích. Tự chọn Terms và Privacy, chọn purchase riêng trước chức năng
công nợ; AI research giữ không tích và không chặn đăng ký. Nếu chưa có tài liệu
research riêng được duyệt, ô research có thể bị vô hiệu hóa. Bấm Tạo tài khoản là
hành động của chính người thử nghiệm, không tạo consent bằng SQL/curl/script.

Với token của chính tài khoản thử nghiệm đã tự chấp thuận, có thể đọc history:

```bash
curl --fail-with-body --max-time 5 \
  -H "Authorization: Bearer ${ACCESS_TOKEN:?token của chính người thử nghiệm}" \
  http://127.0.0.1:18000/api/v1/account-terms/history
curl --fail-with-body --max-time 5 \
  -H "Authorization: Bearer ${ACCESS_TOKEN:?token của chính người thử nghiệm}" \
  http://127.0.0.1:18000/api/v1/terms/history
```

Kiểm tra version/hash đúng, timestamp do server ghi, Terms `accepted`, Privacy
`acknowledged`, purchase là evidence riêng; không có research `granted` khi chưa
tự opt-in. Không đưa token vào Git hoặc hồ sơ public.

## Khôi phục khi có sự cố

Trước khi có consent mới: dừng Backend local và giữ database vừa publication để
điều tra. Nếu cần quay về backup, tạo một database mới từ backup và đổi đường dẫn
local đã được xác nhận; không ghi đè file có history. Sau khi đã có consent, không
xóa/downgrade/legal reset; giữ đầy đủ history, sửa bằng phiên bản duyệt mới.
Tắt readiness flag không vô hiệu hóa một account policy đã được publication.

Thử unlock, top-up, thanh toán/nợ và phần cứng là bước xin phép riêng. Quy trình
này kết thúc ở việc công bố tài liệu và người dùng tự chấp thuận, không thực hiện
giao dịch, tạo nợ hoặc vận hành tủ.

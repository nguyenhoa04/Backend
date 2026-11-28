# Chuẩn bị kích hoạt Partial Payment + Customer Debt — 21/10/2026

**Kết luận hiện tại: chưa đủ điều kiện kích hoạt live.** Không đổi `.env`,
không migration database nguồn, không khởi động/restart Backend live và không
thực hiện thanh toán hoặc mở tủ thật.

## 1. Xác định runtime và database

- Đã kiểm tra danh sách tiến trình trên Mac với quyền đọc cần thiết: không có
  Uvicorn/Gunicorn/Backend Python đang chạy. Các tiến trình Python tìm thấy thuộc
  KiCad MCP/VS Code. `lsof` không có Backend lắng nghe cổng 8000.
- `docker ps` không kết nối được Docker daemon local, kể cả ngoài sandbox.
  Không khởi động Docker để suy đoán runtime.
- Vì vậy **chưa xác định được database của Backend đang phục vụ khách hàng**.
  Cần host, tên service/container hoặc bằng chứng PID/CWD/connection từ người vận
  hành. Kết quả local dưới đây không được coi là kết quả kiểm tra database live.
- Settings đọc lần lượt `.env` ở root, `backend/.env`, sau đó biến môi trường
  của tiến trình có ưu tiên cao hơn. `backend/.env` hiện không tồn tại.
- URL local hiệu lực là `sqlite:///./smart_vending_demo.db`, phụ thuộc CWD.
  Launcher `scripts/run_backend_remote.sh` chuyển vào `backend/`, nên khi dùng
  launcher này database sẽ là
  `/Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db`.
  Chạy từ root sẽ trỏ tới file khác; không được hoán đổi hai file.
- Docker Compose cấu hình database khác nữa:
  `sqlite:////app/data/smart_vending.db`, nằm trong volume `db_data`.
  Không dùng launcher Compose để chỉ kiểm tra: `backend/entrypoint.sh` tự chạy
  `alembic upgrade head` khi container bắt đầu.

Settings local đã kiểm tra, không in secret:

| Setting | Hiện tại | Profile rehearsal |
|---|---|---|
| `DEBT_SETTLEMENT_ENABLED` | `false` | `true` |
| `AUTO_PAY_ON_FINALIZE` | `true` | `true` |
| `MIN_WALLET_BALANCE_TO_UNLOCK` | `50000` | `50000` |
| `DEBT_PROCESSING_JOB_ENABLED` | `false` | `false` |
| `AUTO_CREATE_TABLES` | `false` | `false` |

Profile rehearsal chỉ trỏ tới bản sao riêng. Không sửa hoặc nạp profile này vào
tiến trình live. Settings local vẫn còn `DEBUG=true`; readiness gate yêu cầu
`DEBUG=false` trước production.

## 2. Backup và rehearsal migration

Database được chọn rõ ràng để rehearsal là **ứng viên local của launcher**,
không phải database live đã xác nhận:
`/Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db`.

Artifact riêng tư được giữ tại:
`/private/tmp/debt-runtime-rehearsal-rsz7smcu/`.
Thư mục có quyền 0700; backup chứa dữ liệu cá nhân và không được đưa vào Git.

- Backup nhất quán qua SQLite backup API, kết nối nguồn `mode=ro`, trước khi
  migration bất kỳ bản sao nào: `source-backup.db`, quyền 0400.
- SHA-256 backup:
  `2dea31ba17bea742b34e02b742c629b1706d8964d7f130510f98579c58e44855`.
- Chỉ migration `migrated-copy.db`. Nguồn ban đầu ở `20261008_0015`.
- Sau từng bước, so sánh SHA-256 của toàn bộ giá trị từng hàng, số hàng và SQL
  schema của 25 bảng nghiệp vụ cũ: **81.213 hàng được giữ nguyên**.
- `PRAGMA integrity_check = ok`, `foreign_key_check` không có vi phạm trước/sau.
- Hash file nguồn, backup và `.env` được kiểm tra lại, không đổi.

| Migration | Kết quả trên bản sao | Nội dung kiểm tra |
|---|---|---|
| `20261016_0016` | Thành công | Tạo debt/repayment/reminder/legacy acceptance; không backfill |
| `20261016_0017` | Thành công | Rebuild bảng debt mới trên SQLite, giữ FK, đổi write-off check |
| `20261016_0018` | Thành công | SQLite cho phép nhãn `partially_paid`; PostgreSQL thêm enum |
| `20261017_0019` | Thành công | Registry văn bản, policy generation và append-only consent guards |

`alembic current` và `heads` đều là `20261017_0019`. Chạy lại `upgrade head`
thành công và không đổi dữ liệu/schema logic của bản sao.

**Có schema drift cần review:** `alembic check` trả exit 255, còn 23 nhóm sai
khác giữa schema và ORM. Đối chiếu trước migration có 41 nhóm (gồm các bảng mới
chưa tồn tại); không có nhóm drift mới sau `0016–0019`. Những khác biệt còn lại
gồm server defaults, độ dài VARCHAR/Enum trên SQLite, index
`ix_registration_qr_tokens_cabinet_id` và cách biểu diễn unique constraint của
`payment_attempts.idempotency_key`. Không tự sinh/apply migration để xóa unique
constraint hoặc sửa các bảng tiền. Không coi `alembic check` là đã pass.

Log/manifest: `results.json`, `migration-*.log`, `upgrade-repeat.log`,
`alembic-current.log`, `alembic-heads.log`, `alembic-check.log`,
`schema-drift.json` trong thư mục artifact.

## 3. Điều khoản và consent

Registry trên bản sao pristine sau migration có 0 văn bản, 0 approved documents,
0 consent evidence, 0 legacy acceptances; policy generation bằng 0. Migration
không tạo approval hoặc suy diễn consent của khách hàng cũ.

`PURCHASE_TERMS_VERSION=2026-10-v1` hiện chỉ là giá trị cấu hình; không chứng minh
phê duyệt. URL HTTPS và SHA-256 cấu hình còn thiếu. Chưa có file văn bản đã duyệt,
người duyệt, approval reference hoặc thời điểm phê duyệt được cung cấp.

Trước activation phải có văn bản mua hàng/công nợ thực sự được duyệt, đúng byte
UTF-8 plain text, URL HTTPS công bố đúng nội dung, hash, phiên bản và bằng chứng
phê duyệt. Không dùng DRAFT điều khoản tài khoản/Privacy hoặc tài liệu TEST-ONLY
để thay thế. Người dùng cần tự chấp thuận đúng phiên bản/hash qua consent flow;
không bulk-insert consent, tự tích checkbox hay chuyển acceptance cũ thành bằng
chứng verified.

Readiness CLI với ba flag đích trả exit 2 (`configuration_ready=false`), vì còn
`DEBUG=true`, thiếu URL, hash, file và approval reference. Log:
`configuration-readiness.log`.

## 4. Kiểm thử

`scripts/runtime_validation/test_migrated_partial_payment.py` dùng bản sao riêng
cho từng test từ database đã migration, **không dùng `Base.metadata.create_all`**.
Chỉ thêm actor, sản phẩm, ví và session có nhãn TEST. Các fixture approval/consent
TEST-ONLY chỉ tồn tại trên các bản sao test này; pristine migration copy và backup
không có văn bản/consent được thêm. Không có API network listener hoặc Pi thật.

Sau mỗi test kiểm tra integrity, FK và hash toàn bộ hàng lịch sử cũ; các hàng đó
không bị sửa/xóa. Đã kiểm tra:

- Ví 100.000/50.000/0 với đơn 65.000; đúng tiền trừ ví, nợ và payment status.
- Session hoàn tất và `SETTLED_WITH_DEBT`; ví 0 không có debit giả.
- Immutable final lặp lại không trừ tiền/tạo nợ/giảm tồn kho lần nữa.
- Bốn checkout đồng thời và bốn yêu cầu restart recovery đồng thời.
- `REVIEW_REQUIRED` không thanh toán hoặc tạo công nợ.
- Thiếu approval, DRAFT, hoặc thiếu consent đều bị chặn; hash hiển thị sai
  không tạo acceptance.
- Nạp ví trả nợ trước, duplicate top-up và bốn top-up cùng key chỉ ghi nhận một lần.
- Còn nợ hoặc ví dưới 50.000 đều chặn unlock; hết nợ và đủ ví mới được cấp session.
  Đây là API in-process cho tủ giả, không phát lệnh unlock ra phần cứng.
- Database từ chối debt thứ hai cho cùng order bằng unique constraint.

Kết quả thực tế:

| Kiểm tra | Kết quả |
|---|---|
| Tích hợp trên migrated-copy, gồm concurrency/idempotency/legal gates | **13 passed**, 0 skipped |
| Backend/Pi với PostgreSQL disposable | **1.300 passed, 27 skipped**, 24 warnings |
| PostgreSQL fresh bootstrap tới `0019` | Exit 0 |
| Dừng PostgreSQL test | Exit 0, `server stopped` |
| Readiness CLI với flag đích | Exit 2, đúng vì còn thiếu prerequisites |
| `alembic check` | Exit 255, drift có sẵn đã mô tả; chưa pass |
| `git diff --check` và whitespace các file mới | Không có lỗi |

PostgreSQL rehearsal dùng cluster mới, socket riêng quyền 0700, không kết nối
server PostgreSQL đang có trên cổng 5432. Lần đầu sandbox chặn shared memory;
sau khi được phép chạy cluster tạm ngoài sandbox, toàn bộ runner đạt exit 0.
Không còn defect fresh-bootstrap trong lần chạy thực tế này; không suy diễn từ
ghi chú lỗi lịch sử trong các báo cáo cũ.

27 skips thuộc opt-in benchmark/Flutter loopback và thiếu NumPy/OpenCV; các test
PostgreSQL được cấu hình vào cluster riêng đã chạy. Không chạy lại Flutter trong
nhiệm vụ này vì không thay đổi Flutter. Không coi automated tests là xác nhận
hardware E2E.

Artifact Backend/Pi/PostgreSQL:
`/private/tmp/debt-validation-5cjq6d6q/{results.json,backend-pi.log,backend-pi.xml,postgres-fresh-bootstrap.log,postgres-stop.log}`.
Artifact migrated-copy: `migrated-integration.log` và `migrated-integration.xml`
trong thư mục rehearsal đã nêu. Hai lỗi trong quá trình xây harness (SKU fixture
viết hoa bị chuẩn hóa và helper chỉ nhận HTTP 200 trong khi gate trả HTTP 202)
đã được sửa ở test, không sửa nghiệp vụ để làm tests pass.

## 5. Lệnh tái lập an toàn

Từ root repo, chỉ backup và migration một bản sao mới:

```bash
.venv/bin/python -B scripts/rehearse_partial_payment_runtime.py \
  --source /Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db
```

Lệnh in thư mục artifact mới. Bộ tích hợp cho artifact hiện tại:

```bash
DEBT_REHEARSAL_DIRECTORY=/private/tmp/debt-runtime-rehearsal-rsz7smcu \
DATABASE_URL=sqlite:////private/tmp/debt-runtime-rehearsal-rsz7smcu/unused-app-guard.db \
AUTO_CREATE_TABLES=false DEBT_SETTLEMENT_ENABLED=true AUTO_PAY_ON_FINALIZE=true \
MIN_WALLET_BALANCE_TO_UNLOCK=50000 DEBT_PROCESSING_JOB_ENABLED=false \
REDIS_ENABLED=false PYTHONDONTWRITEBYTECODE=1 \
.venv/bin/python -B -m pytest scripts/runtime_validation/test_migrated_partial_payment.py -q -ra
```

Harness chỉ chấp nhận thư mục rehearsal có manifest hợp lệ, tạo thêm bản sao cho
từng test và không kết nối `DATABASE_URL` guard. Không chạy bộ này bằng URL live.

PostgreSQL và Backend/Pi trong môi trường tự tạo, tự dừng:

```bash
.venv/bin/python -B scripts/validate_debt_management.py --postgres
```

## 6. Trình tự activation live sau khi được duyệt — chưa thực hiện

1. Xác nhận host/API người dùng đang truy cập, PID/container, CWD, biến môi trường
   thực tế và database connection. Với SQLite, ghi rõ absolute path hoặc Docker
   volume/mount; với PostgreSQL, ghi rõ host/port/database/schema mà không lộ mật
   khẩu. Không suy ra database từ `.env` local hoặc `/health`.
2. Chốt revision/code chứa thay đổi partial settlement. Hoàn tất review drift và
   approval pháp lý. Lập cửa sổ bảo trì, ngừng nhận phiên mua mới và xử lý an toàn
   các phiên đang mở; không xóa/reset lịch sử hoặc tự chấp thuận cho khách hàng.
3. Tạo backup nhất quán **của database live vừa xác nhận**, gồm WAL nếu có, lưu
   hash và thử restore vào môi trường riêng. Backup local ở mục 2 không thay thế
   bước này. Rehearse `0016–0019` và tests trên bản sao live mới nhất, không chỉ
   dựa vào kết quả của ứng viên local.
4. Sau approval riêng cho migration, dừng các writer; đặt `DATABASE_URL` absolute
   đúng database, giữ debt/scheduler tắt. Từ `backend/` dùng đúng virtualenv:

   ```bash
   ../.venv/bin/python -B -m alembic current
   ../.venv/bin/python -B -m alembic upgrade 20261017_0019
   ../.venv/bin/python -B -m alembic current
   ```

   Kiểm tra count/hash lịch sử, integrity/FK và revision trước khi tiếp tục.
   Nếu DB live không ở `0015` hoặc engine/schema khác rehearsal, dừng để đánh giá
   lại; không stamp revision hoặc bỏ qua migration lỗi.
5. Chỉ sau khi có approval thật, công bố/đăng ký đúng văn bản bằng CLI hiện có
   `python -B -m app.cli.terms_documents --file ... --version ... --url ...
   --sha256 ... --approver ... --approval-reference ... --approval-timestamp ...
   --expected-generation ...`. Mọi tham số phải từ hồ sơ duyệt; generation đọc
   thực tế, không hard-code. CLI này có ghi database và chưa được chạy live.
6. Kiểm tra URL phục vụ đúng byte/hash, không redirect, UTF-8 `text/plain`.
   Chạy `app.cli.debt_readiness --workers 1 --approved-terms-file <file thật>
   --approval-reference <reference thật>`. Khắc phục blockers thực tế; không bỏ
   qua gate hoặc sử dụng fixture. Khách hàng cũ cần consent lại nếu chưa có bằng
   chứng cho phiên bản hiện hành qua `/api/v1/terms/acceptance`.
7. Sau approval activation, cấu hình đúng nguồn runtime (process/systemd/Docker),
   không chỉ sửa một `.env` không được nạp:

   ```dotenv
   DATABASE_URL=<URL absolute đã xác nhận>
   AUTO_CREATE_TABLES=false
   DEBT_SETTLEMENT_ENABLED=true
   AUTO_PAY_ON_FINALIZE=true
   MIN_WALLET_BALANCE_TO_UNLOCK=50000
   DEBT_PROCESSING_JOB_ENABLED=false
   DEBUG=false
   ```

   Bổ sung thông tin điều khoản đã duyệt; giữ một API worker/instance với kiến
   trúc WebSocket hiện tại. Không cài/bật scheduler reminder/write-off.
8. Restart bằng service thực tế sau approval; đọc lại flags và database từ
   chính process/container đó. Chạy smoke test staging trước, sau đó hardware
   E2E có người giám sát và approval riêng: đóng/khóa vật lý, `SESSION_FINAL`,
   một debit/một debt, completed session, top-up trả nợ và unlock restriction.
   Không dùng tài khoản hoặc tiền thật để thử nghiệm khi chưa được cho phép.
9. Theo dõi receipt/ledger/reconciliation, lỗi review và duplicate. Rollback sau
   khi có debt/consent phải bảo toàn lịch sử; không downgrade/drop bảng hoặc
   khôi phục backup đè lên các giao dịch mới. Dừng nhận phiên mới trước khi thực
   hiện phương án rollback đã duyệt.

## 7. Phạm vi thay đổi trong nhiệm vụ này

Chỉ thêm script rehearsal, bộ test migrated-copy và báo cáo này. Không sửa code
nghiệp vụ, cấu hình live, migrations hoặc các thay đổi chưa commit của nhiệm vụ
trước. Không commit/push/merge.

- `scripts/rehearse_partial_payment_runtime.py`
- `scripts/runtime_validation/test_migrated_partial_payment.py`
- `docs/runtime-activation-rehearsal-2026-10-21.md`

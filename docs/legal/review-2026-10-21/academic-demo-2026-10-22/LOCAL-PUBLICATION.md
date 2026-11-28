# Bước tiếp theo: publication local và đăng ký Flutter

**Chỉ là hướng dẫn; chưa cho phép hoặc thực hiện publication/activation.**
Sử dụng cùng [runbook publication đầy đủ](../PUBLICATION.md). Bản cập nhật
academic chỉ thay tài liệu review, không thay schema, CLI, HTTPS/SHA-256 hay audit.

## 1. Hoàn thiện dữ liệu và artifact cuối

Điền các thông tin còn thiếu trong [owner-inputs.json](../owner-inputs.json), để
người có thẩm quyền rà soát các artifact trong [REVIEW.md](REVIEW.md). NTH/email
đề xuất chưa được tự coi là danh tính/liên hệ đã xác nhận. Không tự chốt retention,
TLS, thời hạn nợ hoặc approval metadata.

Sau khi thống nhất nội dung, tạo release candidate riêng tại
`academic-demo-2026-10-22/release/`; giữ nguyên mọi bản review/source. Version công
bố phải khớp văn bản và manifest; các review ID hiện tại chưa phải approved version.
Trạng thái cuối/ngày hiệu lực là một phần cần duyệt. Account CLI không nhận nội
dung có nhãn DRAFT; không xóa nhãn bằng script rồi coi là được duyệt.

Từ repo root, tính hash release candidate (sau khi đã tạo đủ bốn file, trước duyệt):

```bash
cd /Users/thanhhoa/Documents/Backend
shasum -a 256 \
  docs/legal/review-2026-10-21/academic-demo-2026-10-22/release/terms-of-use.md \
  docs/legal/review-2026-10-21/academic-demo-2026-10-22/release/registration-summary.md \
  docs/legal/review-2026-10-21/academic-demo-2026-10-22/release/privacy-policy.md \
  docs/legal/review-2026-10-21/academic-demo-2026-10-22/release/purchase-debt.txt
```

Người có thẩm quyền duyệt **các hash release thực tế** cùng toàn văn/summary.
Hash trong `review-manifest.json` là hash DRAFT, không dùng thay hồ sơ duyệt.
Nếu sửa một byte thì tính hash và duyệt lại. Hồ sơ/timestamp phải có thực; không
tự lấy thời điểm hiện tại làm ngày phê duyệt.

## 2. HTTPS và manifest sau khi có cho phép publication

Cần chủ dự án chọn host/tên miền trước khi có thể đưa lệnh upload chính xác.
Chỉ sau khi được phép mới upload đúng artifact đã duyệt; giữ URL bất biến, không
redirect, `Content-Type: text/plain; charset=utf-8`, certificate được Mac/điện thoại
tin cậy. Không tắt TLS hoặc sửa byte trên host. Không dùng HTTP cổng 18000 làm
URL tài liệu thay HTTPS.

Dựa trên [account-publication.template.json](../account-publication.template.json),
tạo manifest thật riêng, với paths **tương đối với vị trí manifest**. Không copy
nguyên paths `release/` từ template cha nếu manifest nằm ở thư mục khác.
Manifest nên đặt tại:
`/Users/thanhhoa/Documents/Backend/docs/legal/review-2026-10-21/academic-demo-2026-10-22/account-publication.json`.
Nếu dùng vị trí này, paths là `release/terms-of-use.md`,
`release/registration-summary.md`, `release/privacy-policy.md`.
Điền approved version, URL HTTPS và hash thực từ hồ sơ duyệt. Research không đưa
vào bundle khi chưa có scope và approval riêng.

Xuất các biến cần dùng bằng giá trị thực trong bảng Bước 2 của
[PUBLICATION.md](../PUBLICATION.md); gồm ACCOUNT_MANIFEST, các trường người duyệt/
tham chiếu/timestamp account, các trường file/version/URL/hash/approval purchase.
`PURCHASE_FILE` là đường dẫn tuyệt đối tới artifact purchase release.
Chạy đúng script chỉ đọc ở **Bước 3 PUBLICATION.md** để so byte HTTPS, hash và
profile UTF-8; không chỉ đối chiếu hash do host tự khai báo.

## 3. Xác nhận database, backup, rồi mới gọi CLI được phép

Database mục tiêu đã kiểm tra trong lần chuẩn bị 22/10/2026:
`/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db`, revision
`20261019_0020`, hai policy generation 0, chưa có legal documents/consent.
Không migrate hoặc dùng database gốc. Đọc lại generation ngay trước publication.

Thiết lập terminal riêng (không đổi tiến trình Backend đang chạy):

```bash
cd /Users/thanhhoa/Documents/Backend/backend
export LOCAL_LEGAL_DB=/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
export DATABASE_URL=sqlite:////private/tmp/grab-and-go-registration-e2e-20261021/runtime.db
export AUTO_CREATE_TABLES=false
export DEBT_SETTLEMENT_ENABLED=false
export AUTO_PAY_ON_FINALIZE=false
export MIN_WALLET_BALANCE_TO_UNLOCK=10000
export DEBT_PROCESSING_JOB_ENABLED=false
export REDIS_ENABLED=false
../.venv/bin/python -m alembic current
```

Chạy bước xác nhận chỉ đọc và backup trong **Bước 1 và 4 PUBLICATION.md**. Trước
publication, dừng đúng Backend local khi được phép và không có phiên E2E mở.
Tạo backup 0020 mới, không ghi đè backup trước hoặc database có lịch sử.

**Dừng nếu thiếu approval/ủy quyền publication hoặc bất kỳ thông tin/hash/URL nào.**
Hai lệnh tiếp theo ghi policy có hiệu lực; không phải dry-run. Không chạy với các
file academic review còn DRAFT. Trong terminal đã có các biến thực:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv/bin/python -m app.cli.account_documents \
  --manifest "${ACCOUNT_MANIFEST:?manifest account đã duyệt}" \
  --approver "${ACCOUNT_APPROVER:?người duyệt thật}" \
  --approval-reference "${ACCOUNT_APPROVAL_REFERENCE:?hồ sơ duyệt account}" \
  --approval-timestamp "${ACCOUNT_APPROVAL_TIMESTAMP:?thời điểm duyệt thật có timezone}" \
  --expected-generation "${ACCOUNT_GENERATION:?generation account vừa đọc}"

../.venv/bin/python -m app.cli.terms_documents \
  --file "${PURCHASE_FILE:?artifact purchase đã duyệt}" \
  --version "${PURCHASE_VERSION:?version được duyệt}" \
  --url "${PURCHASE_HTTPS_URL:?URL HTTPS bất biến}" \
  --sha256 "${PURCHASE_SHA256:?hash từ hồ sơ duyệt}" \
  --approver "${PURCHASE_APPROVER:?người duyệt thật}" \
  --approval-reference "${PURCHASE_APPROVAL_REFERENCE:?hồ sơ duyệt purchase}" \
  --approval-timestamp "${PURCHASE_APPROVAL_TIMESTAMP:?thời điểm duyệt thật có timezone}" \
  --expected-generation "${PURCHASE_GENERATION:?generation purchase vừa đọc}"
```

Không hard-code generation 0 nếu registry đã thay đổi. Hai policy commit riêng;
nếu một lệnh thành công thì không chạy lại cả hai hoặc xóa policy/history.
Account policy có hiệu lực ngay khi commit, không tự chờ ngày trong Markdown;
chỉ chạy đúng thời điểm được phê duyệt. Publication không được tự tạo consent.
Purchase CLI hiện không cấm chữ DRAFT, nên phải giữ bước kiểm tra DRAFT/hash
bổ sung trong Bước 3 PUBLICATION.md; tuyệt đối không bỏ qua.

## 4. Backend 18000 và kiểm tra tài liệu, chưa thanh toán

Chỉ sau publication được phép, chạy profile giữ debt/auto-pay OFF:

```bash
cd /Users/thanhhoa/Documents/Backend/backend
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/approval-required.env
set +a
../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 18000 --workers 1
```

Terminal khác:

```bash
curl --fail-with-body --max-time 5 http://127.0.0.1:18000/api/v1/account-terms/registration
curl --fail-with-body --max-time 5 http://127.0.0.1:18000/api/v1/terms/current
```

Yêu cầu: account mode active, registration_required true, Terms/Privacy APPROVED,
version/hash/content đúng bộ đã duyệt, summary đúng hash riêng. Purchase có
approved_document đúng version/hash/HTTPS URL; debt_settlement_enabled vẫn false.
Chạy script **Bước 6 PUBLICATION.md** để đối chiếu cả hash nội dung account API
với manifest được duyệt. Kiểm tra cờ auto-pay ở terminal startup; API purchase
không trả riêng cờ đó.

## 5. Flutter và sự xác nhận của chính người thử nghiệm

```bash
cd /Users/thanhhoa/Documents/Backend/mobile
flutter run -d macos --dart-define=BASE_URL=http://127.0.0.1:18000
```

Điện thoại thật: đọc IP Wi-Fi Mac bằng `ipconfig getifaddr en0`, rồi dùng
`flutter run -d DEVICE_ID --dart-define=BASE_URL=http://IP_MAC_HIEN_TAI:18000`.
Không dùng lại IP cũ. Sửa URL đã lưu trong app nếu cần vì nó ưu tiên dart-define.

Kiểm tra bốn lựa chọn độc lập, không tích sẵn; mở toàn văn Terms/Privacy/purchase,
đối chiếu version và nội dung mô phỏng. Người thử nghiệm tự chọn Terms, xác nhận
đã đọc Privacy và chọn purchase riêng; AI research để không tích, không chặn
đăng ký. Research có thể disabled nếu chưa có scope được duyệt.
Không tự tạo user consent bằng SQL, API script hoặc kế thừa lựa chọn từ DRAFT.
Với token chính tài khoản đã tự xác nhận, dùng hai GET history ở Bước 7
PUBLICATION.md để kiểm tra server timestamp, version/hash và mục đích tách riêng.

Thiếu tài liệu, hash sai, version cũ hoặc chưa approved phải tiếp tục chặn việc
xác nhận tương ứng. Đổi URL/version rồi tải lại phải xóa lựa chọn cũ. Không bật
DEBT_SETTLEMENT_ENABLED để làm checkbox khả dụng.

## 6. E2E mô phỏng cần cho phép tiếp theo

Kịch bản được mô tả nhưng **chưa được thực thi/activation**: ví ảo 50.000 → đơn
65.000 → thanh toán 50.000 → nợ 15.000 → session completed, đơn chưa paid đủ →
nạp 25.000 → trả nợ 15.000 → ví 10.000 → lần mở tiếp đủ điều kiện tài chính nếu
mọi guard khác đạt. Các giá trị đều mô phỏng.
Chưa bật debt/auto-pay, scheduler hoặc vận hành phần cứng trong lượt này; cần
ủy quyền kiểm thử riêng. Không coi việc phê duyệt văn bản là cho phép thực hiện
giao dịch hoặc mở tủ. Không reset/xóa giao dịch hay consent để làm lại kịch bản.

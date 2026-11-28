# Cập nhật giá local và ngưỡng ví — 21/10/2026

Đã cập nhật database local theo launcher Mac
`scripts/run_backend_remote.sh`, trên branch `feat/wallet-balance-guard-realtime`:
`/Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db`.
Không dùng file database rỗng cùng tên ở root. Backend không chạy khi thực hiện.

| Canonical SKU | Giá trước | Giá sau |
|---|---:|---:|
| `pepsi_can_330ml` | 12.000đ | **15.000đ** |
| `milo_180ml` | 12.000đ | **12.000đ** |
| `nabati_cheese_50g` | 12.000đ | **10.000đ** |
| `pocky_strawberry_38g` | 12.000đ | **30.000đ** |
| `th_true_milk_110ml` | 12.000đ | **12.000đ — giữ nguyên** |

## Backup và thay đổi dữ liệu

Backup nhất quán bằng SQLite backup API trước khi ghi:
`/private/tmp/local-price-update-xi96bmkw/before-prices.db`, quyền 0400,
SHA-256 `2dea31ba17bea742b34e02b742c629b1706d8964d7f130510f98579c58e44855`.
`.env` cũ được giữ riêng trong cùng thư mục, không đưa nội dung secret vào báo cáo.

Đã thử cập nhật trên một bản sao trước, sau đó áp dụng một giao dịch
`BEGIN IMMEDIATE` lên database local. Chỉ đổi `unit_price`:

- 3 dòng `products` đổi giá; Milo đã đúng giá nên không ghi lại.
- 6 dòng `cabinet_inventory` đồng bộ giá ở `CAB-DEMO-001` và `CAB-DEMO-002`.
- Vẫn 21 sản phẩm và 10 dòng tồn kho. Không tạo sản phẩm, đổi ID/canonical SKU,
  AI class, số lượng, trọng lượng, calibration hoặc timestamps.
- So sánh toàn bộ giá trị của từng dòng trong 24 bảng khác: giữ nguyên, gồm
  orders/order_items, carts/snapshots, inventory movements, sessions, wallets,
  wallet transactions, payment attempts và consent/history hiện có.
- Integrity check đạt; không có FK violation. Revision vẫn `20261008_0015`;
  không thay đổi schema hoặc thêm bảng công nợ vào database local.
- Không sửa/xóa session `unlocked` hoặc đơn chưa thanh toán đã tồn tại.

Artifact kiểm chứng: `baseline.json`, `price-change-result.json`,
`verified-api-prices.json` trong thư mục backup riêng tư đã nêu.

## Cấu hình và giá có hiệu lực

Chỉ thêm `MIN_WALLET_BALANCE_TO_UNLOCK=10000` vào `.env` local. Các dòng còn lại
giữ nguyên. Đã kiểm tra bằng một process Settings mới: minimum 10.000đ,
`DEBT_SETTLEMENT_ENABLED=false`, `DEBT_PROCESSING_JOB_ENABLED=false`;
`AUTO_PAY_ON_FINALIZE=true` giữ nguyên.

Không đổi default 50.000đ trong source/config mẫu của môi trường khác. Đây là
override local, không phải thay đổi production. Process Backend cần đọc lại
settings ở lần khởi động tiếp theo; không tự khởi động/restart trong nhiệm vụ này.

`Product.unit_price` là nguồn giá phía Backend. Các snapshot giá tồn kho đã được
đồng bộ. Giỏ hàng mới và checkout dùng giá authoritative/captured của Backend;
Flutter đọc giá REST và giỏ hàng realtime, không có giá sản phẩm mới hard-code
vào UI. Lịch sử order và cart cũ được giữ nguyên. Refresh màn hình sản phẩm để
nạp lại giá nếu ứng dụng đang mở.

Chỉ cập nhật database local, không sửa catalog seed dùng chung. Không chạy
`seed_demo.py`: chạy lại seed mặc định có thể ghi đè giá local và thay đổi tồn kho.

## Kết quả kiểm tra

GET API thực tế chạy in-process, đọc một bản sao read-only của database local
đã đổi giá, không tạo HTTP listener hoặc ghi dữ liệu người dùng:

- `/api/v1/admin/products`: cả 5 canonical SKU có đúng giá và ID hiện có.
- `/api/v1/cabinets/code/CAB-DEMO-001/inventory`: đúng giá mới.
- `/api/v1/cabinets/code/CAB-DEMO-002/inventory`: đúng giá mới.

15 tests mới trên database fixture biệt lập kiểm tra:

- Static/dynamic QR, debt flag tắt/bật trong test: 9.999đ bị từ chối,
  10.000đ được cấp session khi các guard khác đạt.
- 1 Pepsi + 1 Pocky + 2 Nabati = 65.000đ. Ví 100.000đ thanh toán đủ;
  ví 50.000đ trừ 50.000đ, nợ 15.000đ; ví 10.000đ nợ 55.000đ;
  ví 0đ nợ toàn bộ và không tạo debit giả. Session hoàn tất, payment status đúng.
- Duplicate final không tạo thêm debit/debt/stock movement.
- Nạp 10.000đ vào nợ 15.000đ: còn nợ 5.000đ, ví 0đ, vẫn bị chặn.
  Nạp 14.999đ: hết nợ, ví 9.999đ, vẫn bị chặn. Nạp thêm 1đ: đủ ngưỡng.
- Thay giá sau checkout không thay giá order hoặc biên nhận đã hoàn tất.

| Kiểm tra | Kết quả |
|---|---|
| Bộ test mới về giá/ngưỡng/checkout | **15 passed** |
| Toàn bộ Backend/Pi | **1.256 passed, 86 skipped** |
| Flutter tests mới, snapshot API local | **5 passed** |
| Flutter toàn bộ, worktree chính | **115 passed, 1 skipped** |
| Flutter toàn bộ, UI redesign worktree | **169 passed, 1 skipped** |
| Flutter analyzer, cả hai worktree | Không có lỗi |
| `git diff --check`, file mới | Không có lỗi whitespace |

Backend tests dùng database in-memory/disposable; các migration regression tests
trong bộ đầy đủ chỉ chạy trên database test tạm, không trên database local.
Các PostgreSQL/Flutter live opt-in và dependency NumPy/OpenCV không có môi trường
tương ứng được skip. Không gọi dịch vụ thanh toán thật hoặc thiết bị.

Flutter tests dùng subset dữ liệu GET API đã kiểm chứng làm fixture, kiểm tra
model sản phẩm/tồn kho, tổng giỏ 65.000đ, UI danh sách tại 320px/1,5× và theme
sáng/tối, cùng UI ngưỡng 10.000đ. Không thay layout/theme/navigation hoặc logic
authentication/payment trong Flutter.

Lỗi test ban đầu được sửa ở harness: helper cũ giả định giỏ một SKU nên chỉ có
một inventory movement, trong khi giỏ mới có ba SKU; tham số fixture Flutter là
`repository`, không phải `repo`. Không sửa nghiệp vụ để làm tests pass.

**Giới hạn runtime:** database local vẫn `0015`, chưa có schema debt/verified
terms. Những luồng cần các bảng đó (gồm unlock guard hiện tại) vẫn cần migration
được duyệt riêng. Kết quả checkout/công nợ/ngưỡng là kiểm chứng trên schema test
đầy đủ, không phải xác nhận vận hành E2E trên database `0015`. Debt runtime và
scheduler vẫn tắt đúng yêu cầu; không tạo approval/consent cho khách hàng thật.

## Tệp thay đổi trong nhiệm vụ này

- `.env`: override ngưỡng local 10.000đ.
- `backend/smart_vending_demo.db`: chỉ 9 dòng giá hiện hành nêu trên.
- `backend/tests/conftest.py`: giữ baseline policy test 50.000đ độc lập với `.env`
  của người vận hành, restore sau test; tests mới chủ động dùng 10.000đ.
- `backend/tests/test_local_price_policy.py`: 15 regression cases.
- `mobile/test/local_catalog_prices_test.dart`.
- `mobile/test/fixtures/local_catalog_prices.json`: subset API, chỉ dữ liệu catalog.
- Báo cáo này.

Hai tệp Flutter test/fixture cũng được thêm vào worktree
`/private/tmp/Backend-mobile-ui-redesign`, branch `feat/mobile-ui-redesign`, để
xác minh bản UI hiện có. Không thay đổi worktree registration/legal.
Những thay đổi chưa commit từ nhiệm vụ trước được giữ nguyên. Không commit,
push, merge, khởi động Backend, bật debt runtime hoặc thao tác phần cứng.

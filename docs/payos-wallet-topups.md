# Nạp ví qua PayOS và thanh toán mua hàng bằng ví

Luồng này bổ sung tiền vào ví nội bộ từ giao dịch PayOS đã xác thực. Sau khi
nạp, luồng SESSION_FINAL hiện có dùng số dư đó để thanh toán đơn khi nhận đủ
bằng chứng đóng cửa, xác nhận khóa và đối soát giỏ hàng. Nạp ví không tạo đơn
mua hàng. Module thanh toán trực tiếp đơn bằng PayOS vẫn hoạt động riêng.

```mermaid
sequenceDiagram
    participant App as Flutter
    participant API as Backend
    participant P as PayOS
    participant DB as Ví và sổ giao dịch
    participant Pi as Gateway
    App->>API: Tạo yêu cầu nạp + Idempotency-Key
    API->>DB: Lưu yêu cầu và mã PayOS cố định
    API->>P: Tạo payment link
    P-->>App: QR và checkout URL qua Backend
    Note over App,P: Khách chuyển khoản qua ứng dụng ngân hàng
    P->>API: Webhook có chữ ký
    API->>API: Xác thực chữ ký, mã, link, VND, số tiền
    API->>DB: Ghi có ví + bút toán + CREDITED trong một transaction
    API-->>App: Cập nhật số dư; app tra cứu trạng thái và tải lại dữ liệu
    Note over Pi,API: Phiên mua hàng và đối soát hiện có
    Pi->>API: SESSION_FINAL sau đóng cửa, khóa và đối soát
    API->>DB: Trừ ví, cập nhật đơn và phiên
    API-->>Pi: ACK trạng thái hoàn tất đã lưu
    API-->>App: Cập nhật đơn, ví và phiên
```

## API và bằng chứng nạp tiền

Các API nạp dùng JWT của chủ ví; Backend lấy `user_id` từ token.

| API | Chức năng |
| --- | --- |
| `POST /api/v1/wallets/me/topups/payos` | Tạo hoặc khôi phục đúng yêu cầu theo `Idempotency-Key` |
| `GET /api/v1/wallets/me/topups/payos/pending` | Tìm yêu cầu chưa giải quyết của tài khoản |
| `GET /api/v1/wallets/me/topups/payos/{id}` | Tra cứu PayOS có xác thực và xử lý kết quả |
| `POST /api/v1/wallets/me/topups/payos/{id}/cancel` | Yêu cầu hủy; giữ trạng thái thực tế nếu thanh toán đã đến |
| `POST /api/v1/payments/payos/webhook` | Webhook chung, xác minh bằng SDK trước khi phân luồng |
| `POST /api/v1/payments/payos/webhook/confirm` | Admin đăng ký URL webhook công khai |

Create nhận `{"amount":100000,"description":"Nap vi"}` và header
`Idempotency-Key` dài 1–128 ký tự. `amount` bắt buộc là số nguyên VND từ
2.000 đến 2.147.483.647; đây là giới hạn của dự án. Số dư không được vượt sức
chứa ví. Cùng key và payload trả lại cùng yêu cầu; key khác payload trả 409.
Một ví không tạo thêm link khi còn yêu cầu chưa giải quyết. Không lấy thời
gian hết hạn trên điện thoại làm bằng chứng PayOS đã đóng link.

Phản hồi gồm `id`, `status`, `is_sandbox`, `checkout_url`, `qr_code`,
`expired_at` và bằng chứng ghi có: `credited`, `wallet_transaction_id`,
`credited_at`, `wallet_balance_after`, `debt_applied`. Các số tiền trả về là
số nguyên VND. Khi khôi phục sau mất phản hồi tạo link, API tra cứu mã PayOS
đã lưu và có thể chỉ trả hosted checkout URL; không tự tạo dữ liệu QR ngân hàng.

Redirect, nút «đã thanh toán» và việc tạo QR không làm tăng số dư. Chỉ webhook
hợp lệ hoặc kết quả tra cứu được SDK xác thực, khớp mã/link và nhận đủ tiền mới
được ghi có. Thiếu/thừa tiền, sai tiền tệ hoặc khoản đã nhận nhưng chưa thể ghi
vào ví được giữ trong trạng thái cần rà soát. App không báo nạp thành công chỉ
vì PayOS báo `PAID`; cần bằng chứng Backend đã ghi nhận `CREDITED`.

## Chống cộng ví nhiều lần và khôi phục

`payos_topups` lưu yêu cầu bền vững trước khi gọi dịch vụ ngoài. Mã nạp thuộc
dải 2.147.483.648–4.294.967.295, tách khỏi mã thanh toán đơn hiện có. Retry sau
timeout sử dụng cùng mã, không tạo một yêu cầu nạp mới.

Webhook và polling khóa ví rồi khóa yêu cầu theo cùng thứ tự. Ghi có dùng
`WalletService.topup_wallet` với key nội bộ `payos-topup:{id}`, nguồn
`payos_topup` và tham chiếu đến yêu cầu. Thay đổi số dư, bút toán và trạng thái
`CREDITED` cùng commit hoặc cùng rollback. Các khóa duy nhất và ràng buộc schema
bảo vệ key/mã/link/bút toán. Webhook lặp hoặc polling sau ghi có không cộng lại.
Thông báo cập nhật chỉ phát sau commit; app vẫn khôi phục được bằng GET nếu
thông báo bị mất.

Nếu bật cơ chế trả công nợ hiện có, tiền nạp đi qua cùng dịch vụ phân bổ nợ.
Biên nhận tách số tiền nạp, số dùng trả nợ và số dư ròng; không giả định số dư
tăng đúng toàn bộ tiền nạp. Module này không bật công nợ hoặc thay đổi chính
sách thanh toán của hệ thống.

Flutter lưu key và payload theo tài khoản **trước** HTTP, khôi phục khi mở lại
app, kiểm tra khoảng 3 giây khi màn hình hoạt động và tra cứu khi app trở lại
foreground. Phản hồi cũ sau logout/đổi tài khoản không được gán sang tài khoản
mới. Sau bằng chứng ghi có, app tải lại ví, công nợ, đơn và phiên; lỗi tải lại
không bị biến thành số dư 0 hoặc một lần nạp khác. Nút cập nhật cho phép thử lại.
App hiển thị QR, cho phép mở checkout HTTPS của PayOS hoặc sao chép link. Chế
độ mô phỏng có nhãn riêng và chỉ chấp nhận checkout HTTP loopback.

## Schema và triển khai

Migration `20261201_0024` nối tiếp `20261201_0023`, thêm `payos_topups` cùng
khóa ngoại tới `users`, `wallets`, `wallet_transactions`, chỉ mục và ràng buộc
bằng chứng ghi có. Không sửa cấu trúc các bảng mua hàng. Downgrade bị từ chối
khi có lịch sử nạp. Đã kiểm tra migration bằng cơ sở dữ liệu tạm; chưa chạy
trên cơ sở dữ liệu vận hành.

Các bước triển khai cần thực hiện trong môi trường vận hành:

1. Sao lưu dữ liệu, cài dependency Backend/Flutter và áp dụng Alembic đến `head`
   theo quy trình triển khai của dự án.
2. Cấu hình `PAYOS_ENABLED=true`, `PAYOS_SANDBOX=false`, `PAYOS_CLIENT_ID`,
   `PAYOS_API_KEY`, `PAYOS_CHECKSUM_KEY` từ kênh PayOS thực tế; đặt return/cancel
   URL HTTPS phù hợp. Giữ `MOCK_WALLET_TOPUP_ENABLED=false`.
3. Công khai Backend qua HTTPS và đăng ký webhook
   `/api/v1/payments/payos/webhook` cho đúng kênh. Kiểm tra firewall, chứng chỉ,
   truy cập từ PayOS và khả năng xử lý webhook khi app đóng.
4. Giữ `AUTO_PAY_ON_FINALIZE=true` nếu dùng tự trừ ví khi hoàn tất mua hàng;
   kiểm tra cấu hình Gateway và xác nhận cửa/khóa trên thiết bị thực.
5. Đối soát một giao dịch thật giá trị nhỏ: tiền ngân hàng, yêu cầu nạp, đúng
   một bút toán, số dư, đơn mua hàng và phiên sau thanh toán.

API mock cũ chỉ hoạt động khi được bật tường minh và bị chặn khi PayOS đang ở
chế độ thật, kể cả cờ mock bị bật nhầm. Namespace key `payos-topup:` không được
client mock sử dụng. Màn hình production không gọi API tự cộng tiền mock.
`MockTopUpScreen` chỉ giữ để phục vụ các ca demo/nghiên cứu cũ; không có route
production dẫn đến màn hình này.

Lần phát triển này không chỉnh `.env`, không chạy migration lên dữ liệu đang
dùng, không bật kênh thanh toán thật và không chuyển tiền ngân hàng. Mã đã triển
khai không đồng nghĩa môi trường hiện tại đã nhận được tiền thật.

## Kiểm thử tái lập

```sh
.venv313/bin/python scripts/test_payos_mock_system.py \
  --output Thesis/02_Experimental_Results/System_Test/PayOS_Wallet_Topup_20261201
.venv313/bin/python scripts/test_payos_wallet_flutter_http.py \
  --output Thesis/02_Experimental_Results/System_Test/PayOS_Wallet_Topup_20261201
```

Lệnh đầu chạy toàn bộ Backend/Gateway/Flutter với DB tách biệt. Lệnh sau mở
Backend và simulator loopback bằng dữ liệu giả, chạy Flutter qua HTTP thật,
kiểm tra webhook trùng và kiểm đếm bút toán trong DB tạm. Hai runner đối chiếu
hash `.env` và các SQLite vận hành, không gọi ngân hàng.

Các ca nạp bao gồm chữ ký lỗi, webhook lặp, số tiền sai, phân quyền, timeout
tạo link, restart/đổi tài khoản, polling thay webhook, rollback ghi có, cạnh
tranh webhook/polling, trả nợ, nạp xong mở tủ và nạp xong mua hàng/đóng tủ/thanh
toán. Ca Gateway dùng mã Gateway thực cùng Backend và PayOS mô phỏng, có mất
ACK và khởi động lại; không phải thử nghiệm phần cứng.

Kết quả và giới hạn được ghi tại
`Thesis/02_Experimental_Results/System_Test/PayOS_Wallet_Topup_20261201/REPORT.md`.
Lần chạy ngày 01/12/2026: Backend/Gateway đạt 1.530 ca, bỏ qua 69; Flutter đạt
190 ca, bỏ qua 4; không có lỗi. Ca HTTP nạp ví chạy riêng đạt, với một yêu cầu,
một bút toán và số dư 100.000 đồng mô phỏng sau hai webhook. Flutter analyzer
không phát hiện vấn đề. Báo cáo/log trong `Thesis` lưu cục bộ.
Các kiểm thử PostgreSQL/live E2E tùy chọn cần môi trường riêng. Chưa kiểm thử
ngân hàng thật, webhook Internet, build native Android/iOS hoặc tủ vật lý trong
lần này.

Tài liệu giao thức: [Python SDK PayOS](https://payos.vn/docs/sdks/back-end/python/)
và [API PayOS](https://payos.vn/docs/api/).

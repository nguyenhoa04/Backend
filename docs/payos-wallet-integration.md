# Tích hợp PayOS vào nhánh ví và công nợ

Mã nguồn được chuyển từ commit [`82ee78e`](https://github.com/nguyenhoa04/Backend/commit/82ee78e8cda17760680ce93a8c887c017be79e68)
của `pongng` trên nhánh `feat/payos-payments` vào cấu trúc `backend/` của
`feat/wallet-balance-guard-realtime`. Giữ nguyên các chức năng ví, công nợ,
SESSION_FINAL, xác thực thiết bị và đặt lại phiên của nhánh đích. Không nhập lại
các tệp Backend ở thư mục gốc từ nhánh `main` cũ.

## Phạm vi và API

Module `payos_payments` được mô tả tại đây dùng để **thanh toán trực tiếp một
đơn hàng chưa trả tiền**. Thanh toán đơn thành công không cộng tiền vào ví hoặc
tạo bút toán trừ ví. Giao diện Flutter nhận diện khoản trả qua PayOS trong biên
nhận; API tạo link cho đơn vẫn được giữ để tương thích.

Luồng **nạp ví PayOS trên Flutter**, sau đó dùng ví mua hàng và tự động thanh
toán khi đóng tủ, đã được bổ sung riêng trong `payos_topups`. Xem
[Nạp ví qua PayOS](payos-wallet-topups.md) để biết API, cơ chế chống cộng lặp,
migration `20261201_0024` và hướng dẫn kiểm thử.

Tất cả đường dẫn dưới đây có tiền tố `/api/v1/payments`.

| API | Quyền | Hành vi |
| --- | --- | --- |
| `POST /orders/{order_id}/payos` | Chủ đơn | Tạo hoặc trả lại link còn hiệu lực |
| `GET /orders/{order_id}/payos` | Chủ đơn hoặc admin | Tra cứu trạng thái có xác thực từ SDK; có thể hoàn tất đơn |
| `POST /orders/{order_id}/payos/cancel` | Chủ đơn | Yêu cầu hủy; kết quả trả về phản ánh trạng thái thực tế |
| `POST /payos/webhook` | Chữ ký PayOS, không yêu cầu JWT | Xác minh payload trước khi cập nhật dữ liệu |
| `POST /payos/webhook/confirm` | Admin | Đăng ký URL webhook với nhà cung cấp |

Create nhận `description`, `return_url`, `cancel_url` tùy chọn; cancel nhận
`cancellation_reason`; confirm nhận `webhook_url`. Client sử dụng `checkout_url`
và `qr_code` được trả về. Redirect đến return/cancel URL không phải bằng chứng
thanh toán: chỉ webhook hợp lệ hoặc tra cứu được SDK xác thực mới được dùng.
Ứng dụng tiếp nhận redirect cần tự cung cấp URL phù hợp; Backend không thêm một
trang checkout hoặc return callback HTML.

## Tính nhất quán với ví, phiên và Gateway

Các thao tác tạo link, webhook và tra cứu khóa cùng một đơn hàng. Trước khi hoàn
tất, kiểm tra lại trạng thái phiên, fence đặt lại phiên, nhóm sự kiện cảm biến
và bằng chứng SESSION_FINAL nếu có. Khóa bản ghi được thực hiện theo cơ chế
hiện có: writer reservation trên SQLite và row lock trên PostgreSQL.

Một đơn chỉ được có một bản ghi PayOS chưa giải quyết. Link còn mở hoặc cần rà
soát chặn thanh toán ví và tạo công nợ tự động cho cùng đơn. Thời gian hết hạn
tại máy không đủ để bỏ chặn: phải tra cứu trạng thái nhà cung cấp hoặc hủy được
xác nhận. Khoản đã nhận nhưng chưa thể ghi nhận vào đơn được giữ để rà soát;
không tự động chuyển thành tiền trong ví.

Webhook lặp được xác nhận mà không hoàn tất phiên hoặc ghi tiền lần thứ hai.
Kiểm tra mã đơn PayOS, payment link ID, tiền tệ VND và số tiền nguyên chính xác.
Phản hồi không hợp lệ, thiếu tiền hoặc thừa tiền không được dùng để hoàn tất
đơn. Đơn trả bằng PayOS không được hoàn tiền bằng API refund ví nội bộ.

Biên nhận và WebSocket bổ sung `payment_method="payos"`, `external_paid`,
`charged=0`, `settlement_state="FULLY_PAID"`. Lịch sử SESSION_FINAL được giữ
nguyên; GET hoặc POST lặp trả projection hiện tại. Pi Gateway chỉ nhả trạng thái
phiên sau ACK `COMPLETED` và xác nhận cửa đóng, khóa an toàn như trước.

## Cấu hình và schema

SDK được cố định tại `payos==1.1.1` trong `backend/requirements.txt`.
`PAYOS_ENABLED=false` là mặc định. Các trường cấu hình mẫu được thêm vào
`.env.example`; không có khóa thật trong mã nguồn. `PAYOS_SANDBOX=true` chỉ
chấp nhận base URL loopback. Academic Demo chỉ cho phép simulator cục bộ.

Migration mới là `20261201_0023`, nối tiếp `20261029_0022`, thêm bảng
`payos_payments`, các khóa, chỉ mục và ràng buộc số tiền/bằng chứng thanh toán.
Không chạy migration trên cơ sở dữ liệu vận hành trong lần tích hợp này.
Trước khi chạy phiên bản Backend mới với dữ liệu vận hành, cần cài dependency,
sao lưu và áp dụng migration bằng quy trình triển khai của dự án; việc bật
thanh toán thật và đăng ký webhook là bước triển khai riêng. Không hạ phiên bản
schema khi bảng PayOS đã có lịch sử.

## Chạy mock test

Từ thư mục gốc, sau khi cài dependency:

```sh
.venv/bin/python scripts/test_payos_mock_system.py --output /tmp/payos-mock-results
```

Runner dùng SQLite trong bộ nhớ/thư mục tạm, tắt Redis, không sử dụng URL
PostgreSQL tùy chọn và không bật các bài live E2E. Nó chạy toàn bộ Backend,
Gateway và Flutter, xuất JUnit, log và `summary.json`; đối chiếu hash `.env` và
các SQLite vận hành trước/sau. Dùng `--skip-mobile` nếu chỉ chạy Python.

Các ca chính: luồng sandbox với SDK thật qua HTTP transport giả lập và chữ ký
thật; quyền truy cập; webhook lỗi/lặp; lệch số tiền; link hết hạn cục bộ; bảo vệ
ví/công nợ; biên nhận/WebSocket; cạnh tranh tạo link và webhook; Gateway chờ
thanh toán, mất ACK, khởi động lại và nhả gate an toàn; migration trên dữ liệu
kiểm thử và từ chối xóa lịch sử.

Có thể mở simulator thủ công, hoàn toàn dùng dữ liệu giả:

```sh
make payos-sandbox PYTHON=.venv/bin/python
```

Simulator chỉ bind `127.0.0.1:8787` và không chỉnh `.env`. Nó dùng các hằng
`sandbox-client`, `sandbox-api-key`, `sandbox-checksum-key` trong mã simulator.
Đây là dịch vụ mô phỏng của dự án. Kiểm thử tự động dùng transport trong bộ nhớ,
không kết nối ngân hàng và không cần mở listener TCP.

Kết quả mock không chứng minh giao dịch thật, kết nối webhook công khai,
triển khai PostgreSQL hay phần cứng đã được kiểm thử. Các bài PostgreSQL/live
E2E tùy chọn được ghi nhận là bỏ qua khi không có môi trường chuyên dụng.

Tài liệu đối chiếu: [Python SDK chính thức](https://payos.vn/docs/sdks/back-end/python/)
và [API chính thức](https://payos.vn/docs/api/).

## Kết quả mock lần tích hợp thanh toán đơn ngày 01/12/2026

Đây là kết quả tại commit `c689c04`, trước khi bổ sung module nạp ví. Kết quả
mới cho nạp ví được ghi riêng trong tài liệu [nạp ví PayOS](payos-wallet-topups.md).

Chạy bằng `.venv313` (môi trường mặc định trong Makefile), SDK PayOS 1.1.1,
NumPy/OpenCV sẵn có và Flutter qua `scripts/test_payos_mock_system.py`:

| Bộ kiểm thử | Đạt | Bỏ qua | Lỗi/thất bại |
| --- | ---: | ---: | ---: |
| Backend và Pi Gateway | 1503 | 68 | 0 |
| Flutter | 184 | 3 | 0 |

68 bài Python bỏ qua gồm 66 bài cần PostgreSQL tách biệt, một benchmark opt-in
và một bài live Flutter/Backend E2E. Ba bài Flutter bỏ qua cần HTTP harness
riêng. Các ca PayOS mock, biên nhận, WebSocket và Gateway khôi phục ACK đều đã
chạy; không dùng tiền thật. Hash các tệp `.env`/SQLite vận hành được giữ nguyên.

Báo cáo cục bộ: `Thesis/02_Experimental_Results/System_Test/PayOS_Integration_20261201/`
gồm `summary.json`, `backend-edge.xml`, `backend-edge.log`, `flutter.log` và
`REPORT.md`. Thư mục Thesis được giữ ở máy theo phạm vi cập nhật mã nguồn.

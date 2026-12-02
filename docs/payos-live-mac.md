# Chạy nạp ví PayOS thật trên Mac

Backend dùng DB SQLite hiện có tại `backend/smart_vending_demo.db`, được chỉ
định bằng đường dẫn tuyệt đối trong `.env.payos-live`. Không dùng file SQLite
rỗng tại thư mục gốc. Tài khoản và lịch sử cũ được giữ; người dùng có thể tự
đăng ký một tài khoản mới để thực hiện giao dịch đầu tiên.

## Cấu hình riêng

`.env.payos-live` chứa khóa kênh PayOS, URL và cấu hình runtime. File được Git
bỏ qua, quyền truy cập nên là `0600`. Không đưa nội dung file vào log, issue,
ảnh chụp hoặc luận văn. File `.env` thông thường không được thay thế.

Các giá trị vận hành của profile này:

```dotenv
PAYOS_ENABLED=true
PAYOS_SANDBOX=false
PAYOS_BASE_URL=https://api-merchant.payos.vn
MOCK_WALLET_TOPUP_ENABLED=false
AUTO_CREATE_TABLES=false
AUTO_PAY_ON_FINALIZE=true
ACADEMIC_DEMO_MODE=false
RUNTIME_ENVIRONMENT=production
DEBUG=false
```

`DATABASE_URL` phải chỉ rõ file hiện có bằng đường dẫn tuyệt đối. Các khóa
`PAYOS_CLIENT_ID`, `PAYOS_API_KEY`, `PAYOS_CHECKSUM_KEY` lấy từ cùng một kênh.
Mức số dư tối thiểu và các chính sách khác tiếp tục lấy từ cấu hình hiện có.

## Sao lưu và migration

Trước khi nâng cấp, dùng SQLite backup API để chụp DB nhất quán và lưu riêng
profile cũ. Bản sao lưu và log vận hành đặt trong `.local/payos-live/`, được
Git bỏ qua. Thư mục và các tệp chứa dữ liệu có quyền `0700`/`0600`.

Chạy thử migration trên một bản sao khác, xác minh dữ liệu cũ còn nguyên rồi
mới nâng cấp DB thực đến `20261201_0024`. Kiểm tra Alembic revision,
`PRAGMA integrity_check`, `PRAGMA foreign_key_check` và đối chiếu dữ liệu cũ.
Không chạy seed, reset, `create_all` hoặc thay số dư để chuẩn bị nạp thật.
Không khôi phục một bản sao lưu cũ sau khi đã phát sinh giao dịch thật nếu chưa
đối soát các giao dịch phát sinh sau thời điểm sao lưu.

## Khởi động lại Backend

Nếu Backend đã chạy, dùng đúng tiến trình/terminal của dịch vụ hiện có; không
khởi động một bản thứ hai cùng cổng. Từ terminal sạch tại thư mục dự án:

```sh
cd backend
../.venv313/bin/python -m uvicorn main:app \
  --env-file ../.env.payos-live \
  --host 0.0.0.0 --port 18000 --workers 1 --no-access-log
```

Uvicorn nạp profile vào môi trường trước khi import ứng dụng. Biến đã được
export trong terminal có thể ưu tiên hơn file; không chạy bằng terminal còn
giữ các biến của simulator hoặc bộ test. Kiểm tra health:

```sh
curl --fail http://127.0.0.1:18000/health
```

## HTTPS và webhook

Máy này dùng ngrok để PayOS truy cập Backend. Từ terminal khác:

```sh
ngrok http http://127.0.0.1:18000 --inspect=false
```

Dùng HTTPS URL do ngrok cấp làm `HTTPS_BASE`. Trong profile:

```text
PAYOS_RETURN_URL=<HTTPS_BASE>/api/v1/payments/payos/return
PAYOS_CANCEL_URL=<HTTPS_BASE>/api/v1/payments/payos/cancel
```

Khởi động lại Backend nếu URL thay đổi. Đăng ký webhook cho đúng kênh trên
PayOS với URL `<HTTPS_BASE>/api/v1/payments/payos/webhook`, hoặc dùng API admin
`POST /api/v1/payments/payos/webhook/confirm` hiện có. PayOS gửi dữ liệu mẫu để
xác thực; chỉ ghi nhận bước này hoàn tất sau khi nhà cung cấp xác nhận thành
công. Kiểm tra không có tài khoản, bút toán hoặc khoản nạp phát sinh từ mẫu.

Trang return/cancel chỉ hướng người dùng quay về app. Query như `status=PAID`
hoặc `code=00` không phải bằng chứng và không thay đổi sổ giao dịch.

## Sử dụng app

Trong cấu hình Backend trên màn hình đăng nhập, nhập HTTPS URL của ngrok,
không thêm `/api/v1`. Dùng bản Flutter đã cập nhật màn hình QR PayOS. Có thể
dùng `http://127.0.0.1:18000` cho app chạy trên chính Mac, nhưng webhook vẫn
phải dùng HTTPS công khai. Điện thoại không dùng localhost của Mac.

Người dùng tự đăng ký tài khoản mới, kiểm tra ví ban đầu, chọn nạp một khoản
nhỏ và chuyển đúng số tiền qua QR trong ứng dụng ngân hàng. Sau đó xác minh:

- Yêu cầu `CREDITED`, có `wallet_transaction_id` và thời điểm ghi nhận.
- Đúng một bút toán TOPUP, đúng số tiền và nguồn `payos_topup`.
- Số dư app khớp DB; cập nhật lại không cộng tiền lần nữa.

Kiểm tra webhook thành công chưa chứng minh giao dịch ngân hàng thật đã hoàn
tất. Chỉ kết luận sau khi đối soát lần nạp thật đầu tiên. Giữ Mac, Backend và
ngrok hoạt động khi nạp. Sau khởi động lại, kiểm tra URL và webhook trước khi
thực hiện giao dịch mới. Backend không tự khởi động cùng macOS trong cấu hình
này.

Tham khảo: [PayOS API](https://payos.vn/docs/api/),
[ngrok](https://ngrok.com/docs/start).

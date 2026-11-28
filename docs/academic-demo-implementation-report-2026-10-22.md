# Báo cáo Academic Demo — 22/10/2026

Đã thêm ACADEMIC_DEMO_MODE OFF mặc định và hoàn thiện đăng ký demo mà không cần external HTTPS hosting. Luồng chính thức tiếp tục yêu cầu approval, HTTPS, SHA-256 và consent đã xác minh; demo không tạo APPROVED hoặc consent pháp lý.

## Kết quả

- Nhánh/worktree giữ nguyên: `feat/wallet-balance-guard-realtime`, `/Users/thanhhoa/Documents/Backend`. Không commit/push/merge, không reset và không bỏ thay đổi có trước.
- Registry chính thức không bị sửa. Đọc đúng các bản academic-demo hiện có, pin SHA-256 manifest và nội dung, Flutter tự tính lại hash. Tài liệu vẫn DRAFT; thông tin vận hành chưa xác nhận vẫn được giữ nguyên.
- Demo bị giới hạn bằng cờ server + `RUNTIME_ENVIRONMENT=local_academic`, SQLite tuyệt đối trong thư mục `/private/tmp/grab-and-go-academic-demo-*`, mã instance và bản ghi database khớp nhau. Từ chối DB có tài liệu/consent chính thức, môi trường production, file/instance không khớp và cờ xung đột. DB đã đánh dấu demo không được dùng ở chế độ chính thức.
- UI navy/mint và năm dòng tóm tắt giữ nguyên; bốn lựa chọn độc lập. Ba tài liệu bắt buộc phải được mở rồi người dùng tự chọn checkbox. Mở/đóng tài liệu không tự chọn ô và không chứng minh người dùng thực sự đã đọc toàn bộ. Server xác minh lại ba xác nhận, instance, version/hash; không tin trạng thái checkbox của client.
- Thỏa thuận có nhãn “Thỏa thuận thử nghiệm — Ví ảo và công nợ mô phỏng”. AI optional mặc định bỏ trống; lựa chọn demo không cấp quyền xử lý dữ liệu nghiên cứu thật. Có API rút lựa chọn demo idempotent, lưu lịch sử riêng.
- Thêm migration 0021 cho hai bảng demo, không seed tài liệu, phê duyệt hay user acknowledgement. Dữ liệu xác nhận demo và user/refresh token được ghi trong cùng giao dịch đăng ký. Lỗi giữa giao dịch rollback toàn bộ.
- Chỉ điều chỉnh việc kiểm tra xác nhận trong môi trường demo; không sửa phép tính thanh toán, tạo nợ, top-up, tồn kho, SESSION_FINAL, Pi hoặc firmware. `REVIEW_REQUIRED` tiếp tục không trừ ví/ghi nợ. Backend trả rõ `accepted=false` cho legal consent và `demo_acknowledged` riêng.

## Database và runtime

Đã tạo mới `/private/tmp/grab-and-go-academic-demo-hbm7x02x/runtime.db` (revision `20261022_0021`) từ nguồn 0020 chỉ đọc. Backup `source-backup.db` quyền 0400; profile `academic-demo.env` quyền 0600. So sánh dữ liệu toàn bộ 35 bảng cũ trước/sau migration không khác biệt. Integrity/FK checks đạt.

Nguồn `/private/tmp/grab-and-go-registration-e2e-20261021/runtime.db` và `backend/smart_vending_demo.db` giữ nguyên SHA-256. Profile mới giữ `DEBT_SETTLEMENT_ENABLED=false`, `AUTO_PAY_ON_FINALIZE=false`, `DEBT_PROCESSING_JOB_ENABLED=false`, `AUTO_CREATE_TABLES=false`, minimum 10000. Chưa đổi Backend đang chạy cổng 18000; chưa chạy giao dịch hay tự tạo xác nhận trên database chuẩn bị cho người dùng.

Giá xác minh: Pepsi 15000, Milo 12000, Nabati 10000, Pocky 30000, TH milk 12000 (không đổi).

## Kiểm thử cuối cùng

- Toàn bộ Backend: **880 passed, 67 skipped**, 24 cảnh báo datetime adapter SQLite từ bộ migration hiện có. Các kiểm thử PostgreSQL yêu cầu DB dùng một lần được cung cấp riêng nên bỏ qua; demo chỉ hỗ trợ SQLite.
- Toàn bộ Flutter: **161 passed, 3 skipped**. Ba live tests không tự chạy khi thiếu URL/harness riêng.
- Flutter analyzer: **No issues found**.
- Flutter AuthRepository/controller -> Backend HTTP thực trên cổng loopback tạm: **1 passed**. Runner migrate DB test từ đầu lên 0021; đăng ký + login + /me thành công; 1 test user, 3 demo acknowledgements, 0 official documents/consents/financial records. Database test: `/private/tmp/grab-and-go-academic-demo-http-test-6msnvup_/runtime.db`.
- Các test mới gồm bắt buộc/tùy chọn, đọc tài liệu rồi chọn tay, inline link không chọn ô, hash/version/instance sai, tải thiếu/hỏng, đổi phiên bản, payload không khớp, rollback, lịch sử owner-only/append-only, rút research preference và từ chối chế độ demo ở production.
- Widget tests ở 320px, 1.5x, sáng/tối không overflow; bản Markdown và plain text thỏa thuận dùng đúng chuỗi đã kiểm tra hash.
- Luồng test SQLite: ví 50000 / đơn 65000 -> SETTLED_WITH_DEBT, trừ 50000, nợ 15000, session completed; replay không ghi trùng; lần mở tiếp bị chặn; nạp 25000 trả nợ 15000, còn ví 10000, unlock được nếu guard khác hợp lệ. REVIEW_REQUIRED không có tác động tài chính.
- `git diff --check`: đạt. Không thử phần cứng, flash, real payment hoặc PostgreSQL thực tế.

Log Backend/Flutter và baseline nằm tại `/private/tmp/academic-demo-implementation-evidence/`.

## File thay đổi trong nhiệm vụ này

Danh sách dưới đây so với baseline đầu nhiệm vụ, không gộp những thay đổi ví/firmware/UI có trước:

- `backend/app/api/v1/api.py`
- `backend/app/api/v1/endpoints/academic_demo.py`
- `backend/app/api/v1/endpoints/account_terms.py`
- `backend/app/api/v1/endpoints/terms.py`
- `backend/app/cli/academic_demo.py`
- `backend/app/core/config.py`
- `backend/app/db/base.py`
- `backend/app/models/academic_demo.py`
- `backend/app/schemas/academic_demo.py`
- `backend/app/schemas/debt.py`
- `backend/app/schemas/user.py`
- `backend/app/services/academic_demo_service.py`
- `backend/app/services/terms_acceptance_service.py`
- `backend/app/services/user_service.py`
- `backend/main.py`
- `backend/migrations/versions/20261022_0021_academic_demo.py`
- `backend/tests/test_academic_demo.py`
- `backend/tests/test_account_consent_migration.py`
- `backend/tests/test_debt_foundation.py`
- `backend/tests/test_historical_migration_repairs.py`
- `docs/academic-demo-implementation-report-2026-10-22.md`
- `docs/academic-demo-local-registration.md`
- `mobile/lib/core/errors/api_error_parser.dart`
- `mobile/lib/features/auth/data/repositories/auth_repository.dart`
- `mobile/lib/features/auth/presentation/providers/auth_provider.dart`
- `mobile/lib/features/auth/presentation/providers/registration_terms_controller.dart`
- `mobile/lib/features/auth/presentation/screens/login_screen.dart`
- `mobile/lib/features/auth/presentation/widgets/registration_document_sheet.dart`
- `mobile/lib/features/auth/presentation/widgets/registration_purchase_consent.dart`
- `mobile/lib/features/auth/presentation/widgets/registration_terms_panel.dart`
- `mobile/lib/features/debt/data/models/debt_models.dart`
- `mobile/lib/features/debt/data/repositories/debt_repository.dart`
- `mobile/lib/features/debt/presentation/providers/debt_provider.dart`
- `mobile/lib/features/debt/presentation/screens/terms_screen.dart`
- `mobile/test/academic_demo_backend_contract_live_test.dart`
- `mobile/test/academic_demo_registration_test.dart`
- `mobile/test/debt_management_test.dart`
- `scripts/test_academic_demo_flutter_http.py`

## Bước tiếp theo

Lệnh bật demo, xác minh API, chạy Flutter Mac/điện thoại, tạo lại DB và rollback nằm trong [hướng dẫn local](academic-demo-local-registration.md). Người dùng tự dừng Backend cũ trước khi chạy profile mới trên 18000. Không cần tạo approval giả hoặc xuất bản HTTPS cho xác nhận demo. Quy trình official trong `registration-legal-local-recovery.md` vẫn riêng và chưa được thực hiện.

Trước công bố chính thức/nghiên cứu thực tế vẫn phải xác nhận các dữ kiện vận hành còn thiếu, hoàn thiện tài liệu, phê duyệt thật và công bố HTTPS; không chuyển các xác nhận demo thành consent chính thức. Chưa bật debt/payment flags cho runtime, chưa cho Pi/ESP32 vận hành trong nhiệm vụ này.

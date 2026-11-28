import 'package:intl/date_symbol_data_local.dart';
import 'package:intl/intl.dart';

/// Display-only Vietnamese labels. API values and identifiers stay unchanged.
class AppVi {
  AppVi._();

  static String currencySymbol(String currency) =>
      currency == 'VND' ? 'đ' : currency;

  static String unit(String code) => switch (code.toLowerCase()) {
    'box' => 'hộp',
    'can' => 'lon',
    'bottle' => 'chai',
    'piece' || 'item' || 'unit' => 'sản phẩm',
    _ => code,
  };

  static String debtStatus(String code) => switch (code.toLowerCase()) {
    'open' => 'Chưa thanh toán',
    'written_off' => 'Đã xóa nợ',
    _ => status(code),
  };

  /// Translate server-generated descriptions, while retaining customer notes.
  static String transactionDescription(String? description, String type) {
    if (description == null || description.isEmpty) return status(type);
    const fixed = {
      'Mock wallet top-up': 'Nạp tiền vào ví mô phỏng',
      'Automatic debt repayment from wallet top-up':
          'Tự động trả công nợ từ tiền nạp ví',
    };
    if (fixed.containsKey(description)) return fixed[description]!;
    const prefixes = {
      'Wallet payment for order ': 'Thanh toán bằng ví cho đơn ',
      'Partial wallet payment for order ':
          'Thanh toán một phần bằng ví cho đơn ',
      'Refund for order ': 'Hoàn tiền cho đơn ',
    };
    for (final entry in prefixes.entries) {
      if (description.startsWith(entry.key)) {
        return '${entry.value}${description.substring(entry.key.length)}';
      }
    }
    return description;
  }

  static String money(num amount, {String currency = 'VND'}) =>
      '${NumberFormat('#,##0', 'vi_VN').format(amount)} ${currency == 'VND' ? 'đ' : currency}';

  static String number(num amount, {int decimals = 0}) => NumberFormat(
    decimals == 0 ? '#,##0' : '#,##0.${'0' * decimals}',
    'vi_VN',
  ).format(amount);

  static DateFormat dateFormat(String pattern) {
    // intl's bundled data is registered synchronously; also works when a screen
    // is embedded in a host/test MaterialApp rather than our application root.
    initializeDateFormatting('vi_VN');
    return DateFormat(pattern, 'vi_VN');
  }

  static String status(String? code) => switch (code?.toLowerCase()) {
    'created' => 'Đã tạo',
    'confirmed' => 'Đã xác nhận',
    'authorized' => 'Đã xác thực',
    'unlocking' => 'Đang mở khóa',
    'unlocked' => 'Đã mở khóa',
    'shopping' || 'active_session' => 'Đang mua sắm',
    'reset_pending' => 'Đang chờ đặt lại',
    'pending_checkout' => 'Chờ thanh toán',
    'finalizing' => 'Đang chốt giỏ hàng',
    'processing' => 'Đang xử lý',
    'awaiting_events' => 'Đang đồng bộ',
    'payment_processing' => 'Đang thanh toán',
    'payment_failed' || 'failed' => 'Thất bại',
    'review_required' => 'Cần xác minh',
    'completed' || 'success' || 'succeeded' || 'settled' => 'Hoàn tất',
    'settled_with_debt' || 'partially_paid' => 'Thanh toán một phần',
    'cancelled' || 'canceled' => 'Đã hủy',
    'paid' => 'Đã thanh toán',
    'unpaid' => 'Chưa thanh toán',
    'pending' => 'Đang chờ',
    'refunded' => 'Đã hoàn tiền',
    'partially_refunded' => 'Hoàn tiền một phần',
    'active' || 'online' => 'Hoạt động',
    'inactive' => 'Ngừng hoạt động',
    'offline' => 'Ngoại tuyến',
    'maintenance' => 'Bảo trì',
    'blocked' => 'Bị khóa',
    'idle' => 'Sẵn sàng',
    'waiting_for_open' => 'Chờ mở cửa',
    'open' || 'opened' => 'Đang mở',
    'closed' => 'Đã đóng',
    'locked' => 'Đã khóa',
    'secured' => 'Đã khóa an toàn',
    'stuck_open' => 'Cửa mở quá lâu',
    'door_open_warning' => 'Cần đóng cửa tủ',
    'approved' => 'Đã phê duyệt',
    'effective' => 'Có hiệu lực',
    'draft' => 'Dự thảo — chưa có hiệu lực',
    'revoked' => 'Đã thu hồi',
    'withdrawn' => 'Đã rút lại',
    'acknowledged' => 'Đã xác nhận',
    'credit' => 'Ghi có',
    'debit' => 'Ghi nợ',
    'topup' => 'Nạp tiền',
    'purchase' || 'sale' => 'Mua hàng',
    'refund' => 'Hoàn tiền',
    'debt_repayment' => 'Trả công nợ',
    'refill' => 'Bổ sung hàng',
    'opening' => 'Tồn đầu kỳ',
    'opening_balance' => 'Tồn đầu kỳ',
    'overdue' => 'Quá hạn',
    'outstanding' => 'Chưa trả hết',
    'resolved' => 'Đã xử lý',
    'user' || 'customer' => 'Khách hàng',
    'operator' => 'Nhân viên vận hành',
    'admin' => 'Quản trị viên',
    _ => 'Chưa xác định',
  };

  static String errorMessage(
    String? message, {
    String? code,
    String fallback = 'Không thể hoàn tất yêu cầu. Vui lòng thử lại.',
  }) {
    final translatedCode = switch (code) {
      'INSUFFICIENT_BALANCE' ||
      'INSUFFICIENT_FUNDS' ||
      'insufficient_balance' =>
        'Số dư ví không đủ. Vui lòng nạp tiền và thử lại.',
      'REQUEST_IN_PROGRESS' =>
        'Yêu cầu đang được xử lý. Vui lòng chờ rồi thử lại.',
      'OUTSTANDING_DEBT' => 'Vui lòng thanh toán hết công nợ trước khi mở tủ.',
      'CABINET_IN_USE' || 'CABINET_BUSY' || 'ACTIVE_SESSION_EXISTS' =>
        'Tủ hoặc tài khoản đang có phiên mua sắm. Vui lòng kiểm tra phiên hiện tại.',
      'CABINET_OFFLINE' ||
      'CABINET_UNAVAILABLE' => 'Tủ hiện chưa sẵn sàng. Vui lòng thử lại sau.',
      'WEIGHT_TIMEOUT' =>
        'Chưa nhận đủ dữ liệu cân. Giao dịch cần được xác minh.',
      'TERMS_ACCEPTANCE_REQUIRED' =>
        'Vui lòng đọc và đồng ý với điều khoản hiện tại trước khi mua hàng.',
      _ => null,
    };
    if (translatedCode != null) return translatedCode;
    final text = message?.trim() ?? '';
    if (text.isEmpty) return fallback;
    const messages = {
      'Insufficient wallet balance.': 'Số dư ví không đủ.',
      'A user with this email already exists.':
          'Email này đã được đăng ký. Vui lòng đăng nhập hoặc dùng email khác.',
      'A user with this phone number already exists.':
          'Số điện thoại này đã được đăng ký. Vui lòng kiểm tra lại.',
      'Request with this Idempotency-Key is already being processed.':
          'Yêu cầu đang được xử lý. Vui lòng chờ rồi thử lại.',
      'Not authenticated': 'Bạn chưa đăng nhập. Vui lòng đăng nhập lại.',
      'Forbidden': 'Bạn không có quyền thực hiện thao tác này.',
      'Not Found': 'Không tìm thấy dữ liệu được yêu cầu.',
      'Request validation failed.':
          'Thông tin chưa hợp lệ. Vui lòng kiểm tra lại.',
      'Request validation failed':
          'Thông tin chưa hợp lệ. Vui lòng kiểm tra lại.',
      'Invalid credentials': 'Email hoặc mật khẩu không đúng.',
      'Cabinet is currently in use': 'Tủ hiện đang được sử dụng.',
    };
    if (messages.containsKey(text)) return messages[text]!;
    // Preserve Vietnamese server feedback; never expose unknown English errors,
    // stack traces, SQL or raw status codes as customer-facing instructions.
    if (RegExp(r'[À-ỹĐđ]').hasMatch(text)) return text;
    return fallback;
  }
}

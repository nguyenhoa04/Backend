/// Centralized API endpoint paths — mirrors the FastAPI router layout.
class ApiEndpoints {
  ApiEndpoints._();

  // ── Users ────────────────────────────────────────────────────
  static const String createUser = '/users';
  static const String loginUser = '/users/login';
  static String getUserById(String userId) => '/users/$userId';

  // ── Admin Users ──────────────────────────────────────────────
  static const String adminUsers = '/admin/users';
  static String adminUser(String userId) => '/admin/users/$userId';

  // ── Auth ─────────────────────────────────────────────────────
  static const String authRegister = '/auth/register';
  static const String authLogin = '/auth/login';
  static const String authRefresh = '/auth/refresh';
  static const String authLogout = '/auth/logout';
  static const String authMe = '/auth/me';

  // ── Wallets ──────────────────────────────────────────────────
  static String getWallet(String userId) => '/wallets/users/$userId';
  static String createWallet(String userId) => '/wallets/users/$userId';
  static String topUpWallet(String userId) => '/wallets/users/$userId/topup';
  static String walletTransactions(String walletId) =>
      '/wallets/$walletId/transactions';

  // ── Debt and purchase terms ─────────────────────────────────
  static const String debtSummary = '/debts/summary';
  static const String debts = '/debts';
  static String debt(String debtId) => '/debts/$debtId';
  static const String debtRepayments = '/debts/repayments';
  static const String currentTerms = '/terms/current';
  static const String termsAcceptance = '/terms/acceptance';

  // ── Registration QR ─────────────────────────────────────────
  static const String validateRegistrationQr = '/registration-qr/validate';

  // ── Cabinets / Admin Refill ─────────────────────────────────
  static const String listCabinets = '/cabinets';
  static String getCabinetInventoryByCode(String cabinetCode) =>
      '/cabinets/code/$cabinetCode/inventory';
  static String getAdminCabinetInventory(String cabinetId) =>
      '/admin/cabinets/$cabinetId/inventory';
  static String refillAdminCabinet(String cabinetId) =>
      '/admin/cabinets/$cabinetId/refill';
  static String getAdminCabinetRefillLogs(String cabinetId) =>
      '/admin/cabinets/$cabinetId/refill-logs';
  static const String adminInventoryMovements = '/admin/inventory-movements';

  // ── Admin Products ──────────────────────────────────────────
  static const String adminProducts = '/admin/products';
  static String adminProduct(String productId) => '/admin/products/$productId';

  // ── Shopping Sessions ────────────────────────────────────────
  static const String openSession = '/sessions/open';
  static const String requestUnlock = '/sessions/request-unlock';
  static const String listSessions = '/sessions';
  static const String getCurrentSession = '/sessions/me/current';
  static String getSessionById(String sessionId) => '/sessions/$sessionId';
  static String getSessionLifecycle(String sessionId) =>
      '/sessions/$sessionId/lifecycle';
  static String finalizeCart(String sessionId) =>
      '/sessions/$sessionId/finalize-cart';

  // ── Device Events ────────────────────────────────────────────
  static const String createDeviceEvent = '/device-events';

  // ── Device Telemetry ─────────────────────────────────────────
  static String getLatestCabinetTelemetry(String cabinetId) =>
      '/device-telemetry/cabinets/$cabinetId/latest';
  static String getLatestCabinetTelemetryByCode(String cabinetCode) =>
      '/device-telemetry/cabinet-codes/$cabinetCode/latest';
  static String getLatestSessionTempCart(String sessionId) =>
      '/device-telemetry/sessions/$sessionId/temp-cart';
  static const String pushSessionTempCart = '/device-telemetry/temp-cart';

  // ── Orders ───────────────────────────────────────────────────
  static const String listOrders = '/orders';
  static const String listMyOrders = '/orders/me';
  static const String createOrderFromSession = '/orders/from-session';
  static String getOrderById(String orderId) => '/orders/$orderId';
  static String getOrderBySession(String sessionId) =>
      '/orders/by-session/$sessionId';

  // ── Payments ─────────────────────────────────────────────────
  static String payOrder(String orderId) => '/payments/orders/$orderId/pay';
  static String paymentAttempts(String orderId) =>
      '/payments/orders/$orderId/attempts';
  static String refundOrder(String orderId) =>
      '/payments/orders/$orderId/refund';
}

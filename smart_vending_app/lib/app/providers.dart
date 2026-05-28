import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/config/backend_config_controller.dart';
import '../core/network/api_client.dart';
import '../core/storage/backend_config_storage.dart';
import '../core/storage/token_storage.dart';
import '../features/admin_refill/data/repositories/admin_inventory_repository.dart';
import '../features/admin_refill/presentation/providers/admin_inventory_provider.dart';
import '../features/auth/data/repositories/auth_repository.dart';
import '../features/auth/presentation/providers/auth_provider.dart';
import '../features/demo/data/repositories/demo_backend_repository.dart';
import '../features/demo/data/services/demo_api_service.dart';
import '../features/demo/presentation/providers/demo_provider.dart';
import '../features/orders/data/repositories/order_repository.dart';
import '../features/orders/presentation/providers/order_provider.dart';
import '../features/qr_access/data/repositories/qr_access_repository.dart';
import '../features/qr_access/presentation/providers/qr_access_provider.dart';
import '../features/qr_scan/data/repositories/registration_qr_repository.dart';
import '../features/sessions/data/repositories/session_repository.dart';
import '../features/sessions/presentation/providers/session_provider.dart';
import '../features/qr_scan/presentation/providers/qr_scan_provider.dart';
import '../features/wallet/data/repositories/wallet_repository.dart';
import '../features/wallet/presentation/providers/wallet_provider.dart';

// ── Singletons ────────────────────────────────────────────────────────────
final _tokenStorage = TokenStorage();
final _backendConfigStorage = BackendConfigStorage();
final _apiClient = ApiClient(
  tokenStorage: _tokenStorage,
  backendConfigStorage: _backendConfigStorage,
);

// ── Repositories ──────────────────────────────────────────────────────────
final _authRepo = AuthRepository(api: _apiClient);
final _authProviderInstance = AuthProvider(
  authRepo: _authRepo,
  tokenStorage: _tokenStorage,
);
final _adminInventoryRepo = AdminInventoryRepository(api: _apiClient);
final _walletRepo = WalletRepository(api: _apiClient);
final _qrAccessRepo = QrAccessRepository(api: _apiClient);
final _registrationQrRepo = RegistrationQrRepository(api: _apiClient);
final _sessionRepo = SessionRepository(api: _apiClient);
final _orderRepo = OrderRepository(api: _apiClient);
final _demoBackendRepo = DemoBackendRepository(api: _apiClient);
final _demoApiService = DemoApiService(backend: _demoBackendRepo);

// ── Providers (global) ────────────────────────────────────────────────────

/// Auth state — global because it determines routing & user context.
final authProvider = ChangeNotifierProvider<AuthProvider>((_) {
  _apiClient.setAuthExpiredHandler(_authProviderInstance.expireLocalSession);
  return _authProviderInstance;
});

final adminInventoryProvider = ChangeNotifierProvider<AdminInventoryProvider>(
  (_) => AdminInventoryProvider(repo: _adminInventoryRepo),
);

/// Backend URL state — editable from the login screen for device testing.
final backendConfigProvider = ChangeNotifierProvider<BackendConfigController>(
  (_) => BackendConfigController(storage: _backendConfigStorage),
);

/// Wallet state — global so balance is visible across screens.
final walletProvider = ChangeNotifierProvider<WalletProvider>(
  (_) => WalletProvider(repo: _walletRepo),
);

/// QR access — could be feature-scoped, but kept global for simplicity.
final qrAccessProvider = ChangeNotifierProvider<QrAccessProvider>(
  (_) => QrAccessProvider(repo: _qrAccessRepo),
);

/// Session state.
final sessionProvider = ChangeNotifierProvider<SessionProvider>(
  (_) => SessionProvider(repo: _sessionRepo),
);

/// Order state.
final orderProvider = ChangeNotifierProvider<OrderProvider>(
  (_) => OrderProvider(repo: _orderRepo),
);

/// QR scan state — ephemeral, no repository needed.
final qrScanProvider = ChangeNotifierProvider<QrScanProvider>(
  (_) => QrScanProvider(registrationRepo: _registrationQrRepo),
);

/// Demo flow state for graduation-project presentation mode.
final demoProvider = ChangeNotifierProvider<DemoProvider>(
  (_) => DemoProvider(service: _demoApiService),
);

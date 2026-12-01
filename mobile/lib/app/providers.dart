import 'package:smart_vending_app/features/admin_sessions/data/admin_session_repository.dart';
import 'package:smart_vending_app/features/admin_sessions/presentation/admin_session_provider.dart';
import '../features/auth/presentation/providers/registration_terms_controller.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/config/backend_config_controller.dart';
import '../core/network/api_client.dart';
import '../core/storage/backend_config_storage.dart';
import '../core/storage/token_storage.dart';
import '../features/admin_refill/data/repositories/admin_inventory_repository.dart';
import '../features/admin_refill/presentation/providers/admin_inventory_provider.dart';
import '../features/admin_products/data/repositories/admin_product_repository.dart';
import '../features/admin_products/presentation/providers/admin_product_provider.dart';
import '../features/admin_users/data/repositories/admin_user_repository.dart';
import '../features/admin_users/presentation/providers/admin_user_provider.dart';
import '../features/admin_inventory_movements/data/repositories/inventory_movement_repository.dart';
import '../features/admin_inventory_movements/presentation/providers/inventory_movement_provider.dart';
import '../features/auth/data/repositories/auth_repository.dart';
import '../features/auth/presentation/providers/auth_provider.dart';
import '../features/demo/data/repositories/demo_backend_repository.dart';
import '../features/demo/data/services/demo_api_service.dart';
import '../features/demo/presentation/providers/demo_provider.dart';
import '../features/debt/data/repositories/debt_repository.dart';
import '../features/debt/presentation/providers/debt_provider.dart';
import '../features/orders/data/repositories/order_repository.dart';
import '../features/orders/presentation/providers/order_provider.dart';
import '../features/qr_scan/data/repositories/registration_qr_repository.dart';
import '../features/sessions/data/repositories/session_repository.dart';
import '../features/sessions/data/services/session_cart_realtime_service.dart';
import '../features/sessions/presentation/providers/session_provider.dart';
import '../features/qr_scan/presentation/providers/qr_scan_provider.dart';
import '../features/wallet/data/repositories/wallet_repository.dart';
import '../features/wallet/presentation/providers/wallet_provider.dart';
import '../features/wallet/presentation/providers/payos_topup_provider.dart';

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
final _adminProductRepo = AdminProductRepository(api: _apiClient);
final _adminUserRepo = AdminUserRepository(api: _apiClient);
final _inventoryMovementRepo = InventoryMovementRepository(api: _apiClient);
final _walletRepo = WalletRepository(api: _apiClient);
final _debtRepo = DebtRepository(api: _apiClient);
final _registrationQrRepo = RegistrationQrRepository(api: _apiClient);
final _sessionRepo = SessionRepository(api: _apiClient);
final _sessionCartRealtimeService = SessionCartRealtimeService(
  tokenStorage: _tokenStorage,
  backendConfigStorage: _backendConfigStorage,
);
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

final adminProductProvider = ChangeNotifierProvider<AdminProductProvider>(
  (_) => AdminProductProvider(repository: _adminProductRepo),
);

final adminUserProvider = ChangeNotifierProvider<AdminUserProvider>(
  (_) => AdminUserProvider(repository: _adminUserRepo),
);

final inventoryMovementProvider =
    ChangeNotifierProvider<InventoryMovementProvider>(
      (_) => InventoryMovementProvider(repository: _inventoryMovementRepo),
    );

/// Backend URL state — editable from the login screen for device testing.
final backendConfigProvider = ChangeNotifierProvider<BackendConfigController>(
  (_) => BackendConfigController(storage: _backendConfigStorage),
);

/// Wallet state — global so balance is visible across screens.
final walletProvider = ChangeNotifierProvider<WalletProvider>(
  (_) => WalletProvider(repo: _walletRepo),
);

final payosTopupProvider =
    ChangeNotifierProvider.autoDispose<PayosTopupProvider>((ref) {
      final controller = PayosTopupProvider(
        repository: _walletRepo,
        storage: _tokenStorage,
        userId: ref.read(authProvider).user?.id,
      );
      ref.listen(
        authProvider.select((auth) => auth.user?.id),
        (_, id) => controller.bindUser(id),
      );
      return controller;
    });

final debtProvider = ChangeNotifierProvider<DebtProvider>(
  (_) => DebtProvider(repository: _debtRepo),
);

/// Session state.
final sessionProvider = ChangeNotifierProvider<SessionProvider>(
  (ref) => SessionProvider(
    onFinancialRefresh: () => ref.read(debtProvider).refresh(),
    repo: _sessionRepo,
    realtimeService: _sessionCartRealtimeService,
  ),
);

/// Order state.
final orderProvider = ChangeNotifierProvider<OrderProvider>(
  (_) => OrderProvider(repo: _orderRepo, debtRepository: _debtRepo),
);

/// QR scan state — ephemeral, no repository needed.
final qrScanProvider = ChangeNotifierProvider<QrScanProvider>(
  (_) => QrScanProvider(registrationRepo: _registrationQrRepo),
);

/// Demo flow state for graduation-project presentation mode.
final demoProvider = ChangeNotifierProvider<DemoProvider>(
  (_) => DemoProvider(service: _demoApiService),
);

// Account Terms/Privacy/research are independent of purchase/debt acceptance.
final registrationTermsProvider =
    ChangeNotifierProvider.autoDispose<RegistrationTermsController>(
      (ref) => RegistrationTermsController(_apiClient),
    );

final adminSessionProvider =
    ChangeNotifierProvider.autoDispose<AdminSessionProvider>(
      (_) => AdminSessionProvider(
        repository: AdminSessionRepository(api: _apiClient),
      ),
    );

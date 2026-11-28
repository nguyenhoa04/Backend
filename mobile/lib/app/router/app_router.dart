import 'package:smart_vending_app/features/admin_sessions/presentation/admin_sessions_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/screens/admin_dashboard_screen.dart';
import 'package:smart_vending_app/features/admin_inventory_movements/presentation/screens/inventory_movement_screen.dart';
import 'package:smart_vending_app/features/admin_products/presentation/screens/admin_product_form_screen.dart';
import 'package:smart_vending_app/features/admin_products/presentation/screens/admin_product_list_screen.dart';
import 'package:smart_vending_app/features/admin_users/presentation/screens/admin_user_form_screen.dart';
import 'package:smart_vending_app/features/admin_users/presentation/screens/admin_user_list_screen.dart';
import 'package:smart_vending_app/features/admin_refill/presentation/screens/admin_cabinet_detail_screen.dart';
import 'package:smart_vending_app/features/admin_refill/presentation/screens/admin_cabinet_list_screen.dart';
import 'package:smart_vending_app/features/admin_refill/presentation/screens/admin_refill_form_screen.dart';
import 'package:smart_vending_app/features/admin_refill/presentation/screens/admin_refill_history_screen.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/splash_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_history_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_home_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_result_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_session_screen.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_detail_screen.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_history_screen.dart';
import 'package:smart_vending_app/features/profile/presentation/screens/profile_screen.dart';
import 'package:smart_vending_app/features/qr_scan/presentation/screens/mock_scan_screen.dart';
import 'package:smart_vending_app/features/qr_scan/presentation/screens/qr_result_screen.dart';
import 'package:smart_vending_app/features/qr_scan/presentation/screens/qr_scanner_screen.dart';
import 'package:smart_vending_app/features/sessions/data/models/open_cabinet_session_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/screens/session_active_screen.dart';
import 'package:smart_vending_app/features/sessions/presentation/screens/session_status_screen.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/topup_screen.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/wallet_screen.dart';
import 'home_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/screens/debt_screen.dart';
import 'package:smart_vending_app/features/debt/presentation/screens/terms_screen.dart';

/// Application route configuration with auth-aware redirect.
class AppRouter {
  AppRouter._();

  /// Build the router with a [WidgetRef] so it can read auth state.
  static GoRouter router(WidgetRef ref) {
    final auth = ref.read(authProvider);

    return GoRouter(
      initialLocation: '/',
      debugLogDiagnostics: true,

      // ── Auth-aware redirect ────────────────────────────────────
      redirect: (context, state) {
        final isLoggedIn = auth.isLoggedIn;
        final isSplash = state.matchedLocation == '/';
        final isLoginOrRegister = state.matchedLocation == '/login';
        final isQrScan = state.matchedLocation == '/qr-scan';
        final isQrScanResult = state.matchedLocation == '/qr-scan/result';
        final isAdminRoute = state.uri.path.startsWith('/admin');

        // Still on splash → let splash handle auto-login.
        if (isSplash) return null;

        // Allow guests to scan a registration QR before logging in.
        if (!isLoggedIn && !isLoginOrRegister && !isQrScan && !isQrScanResult) {
          return '/login';
        }

        if (isLoggedIn && isAdminRoute && auth.user?.isAdmin != true) {
          return '/home';
        }

        // Logged in but going to login → send to the role-appropriate landing page.
        if (isLoggedIn && isLoginOrRegister) {
          return auth.user?.isAdmin == true ? '/admin/dashboard' : '/home';
        }

        return null; // No redirect needed.
      },

      routes: [
        GoRoute(path: '/', builder: (_, __) => const SplashScreen()),
        GoRoute(
          path: '/login',
          builder: (_, state) => LoginScreen(
            initialRegisterMode:
                state.uri.queryParameters['mode'] == 'register',
            initialInviteCode: state.uri.queryParameters['invite_code'],
            initialRegistrationToken:
                state.uri.queryParameters['registration_token'],
            initialCabinetRef: state.uri.queryParameters['cabinet_ref'],
            initialCabinetName: state.uri.queryParameters['cabinet_name'],
            initialValidationMessage:
                state.uri.queryParameters['validation_message'],
            isRegistrationQrValidated:
                state.uri.queryParameters['validated_registration_qr'] ==
                'true',
            postAuthRedirect: state.uri.queryParameters['redirect'],
            postAuthCabinetCode: state.uri.queryParameters['cabinet_code'],
          ),
        ),
        GoRoute(path: '/home', builder: (_, __) => const HomeScreen()),
        GoRoute(path: '/demo', builder: (_, __) => const DemoHomeScreen()),
        GoRoute(
          path: '/demo/session',
          builder: (_, __) => const DemoSessionScreen(),
        ),
        GoRoute(
          path: '/demo/result',
          builder: (_, __) => const DemoResultScreen(),
        ),
        GoRoute(
          path: '/demo/history',
          builder: (_, __) => const DemoHistoryScreen(),
        ),
        GoRoute(path: '/terms', builder: (_, __) => const TermsScreen()),
        GoRoute(path: '/debts', builder: (_, __) => const DebtScreen()),
        GoRoute(
          path: '/debts/:debtId',
          builder: (_, state) =>
              DebtScreen(debtId: state.pathParameters['debtId']),
        ),
        GoRoute(path: '/wallet', builder: (_, __) => const WalletScreen()),
        GoRoute(path: '/topup', builder: (_, __) => const TopUpScreen()),
        GoRoute(path: '/qr-scan', builder: (_, __) => const QrScannerScreen()),
        GoRoute(
          path: '/qr-scan/result',
          builder: (_, __) => const QrResultScreen(),
        ),
        GoRoute(
          path: '/session-active',
          builder: (_, state) {
            final session = state.extra;
            if (session is OpenCabinetSessionModel) {
              return SessionActiveScreen(session: session);
            }
            return const MockScanScreen();
          },
        ),
        GoRoute(
          path: '/sessions',
          builder: (_, __) => const SessionStatusScreen(),
        ),
        GoRoute(
          path: '/orders',
          builder: (_, __) => const OrderHistoryScreen(),
        ),
        GoRoute(
          path: '/orders/:orderId',
          builder: (_, state) =>
              OrderDetailScreen(orderId: state.pathParameters['orderId']!),
        ),
        GoRoute(
          path: '/admin/sessions',
          builder: (_, __) => const AdminSessionsScreen(),
        ),
        GoRoute(
          path: '/admin/dashboard',
          builder: (_, __) => const AdminDashboardScreen(),
        ),
        GoRoute(
          path: '/admin/cabinets',
          builder: (_, __) => const AdminCabinetListScreen(),
        ),
        GoRoute(
          path: '/admin/cabinets/:cabinetId',
          builder: (_, state) => AdminCabinetDetailScreen(
            cabinetId: state.pathParameters['cabinetId']!,
          ),
        ),
        GoRoute(
          path: '/admin/cabinets/:cabinetId/refill',
          builder: (_, state) => AdminRefillFormScreen(
            cabinetId: state.pathParameters['cabinetId']!,
          ),
        ),
        GoRoute(
          path: '/admin/cabinets/:cabinetId/refill-logs',
          builder: (_, state) => AdminRefillHistoryScreen(
            cabinetId: state.pathParameters['cabinetId']!,
          ),
        ),
        GoRoute(
          path: '/admin/products',
          builder: (_, __) => const AdminProductListScreen(),
        ),
        GoRoute(
          path: '/admin/products/new',
          builder: (_, __) => const AdminProductFormScreen(),
        ),
        GoRoute(
          path: '/admin/products/:productId/edit',
          builder: (_, state) => AdminProductFormScreen(
            productId: state.pathParameters['productId']!,
          ),
        ),
        GoRoute(
          path: '/admin/inventory-movements',
          builder: (_, state) => InventoryMovementScreen(
            initialCabinetId: state.uri.queryParameters['cabinetId'],
          ),
        ),
        GoRoute(
          path: '/admin/users',
          builder: (_, __) => const AdminUserListScreen(),
        ),
        GoRoute(
          path: '/admin/users/new',
          builder: (_, __) => const AdminUserFormScreen(),
        ),
        GoRoute(
          path: '/admin/users/:userId/edit',
          builder: (_, state) =>
              AdminUserFormScreen(userId: state.pathParameters['userId']!),
        ),
        GoRoute(path: '/profile', builder: (_, __) => const ProfileScreen()),
      ],

      errorBuilder: (context, state) => Scaffold(
        appBar: AppBar(title: const Text('Không tìm thấy trang')),
        body: Center(child: Text('Không tìm thấy đường dẫn: ${state.uri}')),
      ),
    );
  }
}

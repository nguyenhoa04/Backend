import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/login_screen.dart';
import 'package:smart_vending_app/features/auth/presentation/screens/splash_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_history_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_home_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_result_screen.dart';
import 'package:smart_vending_app/features/demo/presentation/screens/demo_session_screen.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_detail_screen.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_history_screen.dart';
import 'package:smart_vending_app/features/profile/presentation/screens/profile_screen.dart';
import 'package:smart_vending_app/features/qr_access/presentation/screens/qr_access_screen.dart';
import 'package:smart_vending_app/features/sessions/presentation/screens/session_status_screen.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/topup_screen.dart';
import 'package:smart_vending_app/features/wallet/presentation/screens/wallet_screen.dart';
import 'home_screen.dart';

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

        // Still on splash → let splash handle auto-login.
        if (isSplash) return null;

        // Not logged in and not already going to login → force login.
        if (!isLoggedIn && !isLoginOrRegister) return '/login';

        // Logged in but going to login → send to home.
        if (isLoggedIn && isLoginOrRegister) return '/home';

        return null; // No redirect needed.
      },

      routes: [
        GoRoute(path: '/', builder: (_, __) => const SplashScreen()),
        GoRoute(path: '/login', builder: (_, __) => const LoginScreen()),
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
        GoRoute(path: '/wallet', builder: (_, __) => const WalletScreen()),
        GoRoute(path: '/topup', builder: (_, __) => const TopUpScreen()),
        GoRoute(path: '/qr-access', builder: (_, __) => const QrAccessScreen()),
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
        GoRoute(path: '/profile', builder: (_, __) => const ProfileScreen()),
      ],

      errorBuilder: (context, state) => Scaffold(
        appBar: AppBar(title: const Text('Page Not Found')),
        body: Center(child: Text('Route not found: ${state.uri}')),
      ),
    );
  }
}

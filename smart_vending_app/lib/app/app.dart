import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';

import 'router/app_router.dart';
import 'theme/app_theme.dart';

/// The root widget of the application.
///
/// It also clears feature state when the authenticated user logs out so
/// global providers do not leak stale demo data into the next session.
class SmartVendingApp extends ConsumerStatefulWidget {
  const SmartVendingApp({super.key});

  @override
  ConsumerState<SmartVendingApp> createState() => _SmartVendingAppState();
}

class _SmartVendingAppState extends ConsumerState<SmartVendingApp> {
  ProviderSubscription<AuthProvider>? _authSubscription;

  @override
  void initState() {
    super.initState();

    _authSubscription = ref.listenManual(authProvider, (previous, next) {
      final wasLoggedIn = previous?.isLoggedIn ?? false;
      final isLoggedIn = next.isLoggedIn;

      if (!wasLoggedIn && isLoggedIn && next.user != null) {
        // New and restored sessions should always have a wallet ready.
        Future.microtask(
          () => ref.read(walletProvider).ensureWallet(next.user!.id),
        );
      }

      if (wasLoggedIn && !isLoggedIn) {
        ref.read(walletProvider).reset();
        ref.read(qrAccessProvider).clear();
        ref.read(qrScanProvider).clear();
        ref.read(sessionProvider).clear();
        ref.read(orderProvider).clear();
        ref.read(demoProvider).reset();
      }
    });
  }

  @override
  void dispose() {
    _authSubscription?.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: 'Smart Vending',
      theme: AppTheme.light,
      debugShowCheckedModeBanner: false,
      routerConfig: AppRouter.router(ref),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';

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
  ProviderSubscription<String?>? _authSubscription;
  late final GoRouter _router;

  @override
  void initState() {
    super.initState();

    _router = AppRouter.router(ref);

    // `authProvider` is a ChangeNotifierProvider, so listening to it directly
    // yields the same instance for `previous` and `next`. Select the logged-in
    // user id instead so login/logout transitions are actually observable.
    _authSubscription = ref.listenManual<String?>(
      authProvider.select((auth) => auth.user?.id),
      (previousUserId, nextUserId) {
        final wasLoggedIn = previousUserId != null;
        final isLoggedIn = nextUserId != null;

        if (!wasLoggedIn && isLoggedIn) {
          // New and restored sessions should always have a wallet ready.
          Future.microtask(
            () => ref.read(walletProvider).ensureWallet(nextUserId),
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
      },
    );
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
      routerConfig: _router,
    );
  }
}

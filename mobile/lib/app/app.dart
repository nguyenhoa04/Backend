import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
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

class _SmartVendingAppState extends ConsumerState<SmartVendingApp>
    with WidgetsBindingObserver {
  ProviderSubscription<AuthProvider>? _authSubscription;
  String? _userId;
  Timer? _debtTimer;

  @override
  void initState() {
    super.initState();

    WidgetsBinding.instance.addObserver(this);
    _authSubscription = ref.listenManual(authProvider, (previous, next) {
      final userId = next.isLoggedIn ? next.user?.id : null;
      if (userId == _userId) return;
      final hadUser = _userId != null;
      _userId = userId;
      _debtTimer?.cancel();
      if (hadUser) {
        ref.read(walletProvider).reset();
        ref.read(debtProvider).reset();
        ref.read(qrScanProvider).clear();
        ref.read(sessionProvider).clear();
        ref.read(orderProvider).clear();
        ref.read(demoProvider).reset();
      }
      if (userId != null) {
        Future.microtask(() async {
          await ref.read(walletProvider).ensureWallet(userId);
          if (mounted && _userId == userId) {
            await ref.read(debtProvider).refresh();
          }
        });
        _debtTimer = Timer.periodic(const Duration(seconds: 15), (_) {
          if (mounted && _userId == userId) ref.read(debtProvider).refresh();
        });
      }
    }, fireImmediately: true);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _debtTimer?.cancel();
    _authSubscription?.close();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _userId != null) {
      ref.read(debtProvider).refresh();
      ref.read(walletProvider).loadWallet(_userId!, silent: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: 'Smart Vending',
      locale: const Locale('vi', 'VN'),
      supportedLocales: const [Locale('vi', 'VN')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      theme: AppTheme.light,
      debugShowCheckedModeBanner: false,
      routerConfig: AppRouter.router(ref),
    );
  }
}

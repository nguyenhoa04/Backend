import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/features/auth/data/repositories/auth_repository.dart';
import 'package:smart_vending_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';
import 'package:smart_vending_app/features/orders/presentation/screens/order_detail_screen.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_transaction_model.dart';
import 'package:smart_vending_app/features/wallet/data/repositories/wallet_repository.dart';
import 'package:smart_vending_app/features/wallet/presentation/providers/wallet_provider.dart';
import 'session_balance_test.dart' show balance;
import 'session_cart_live_test.dart'
    show FakeRealtimeService, FakeSessionRepository;
import 'session_lifecycle_test.dart' show FakeOrderRepository, lifecycle;

ApiClient api() => ApiClient(
  tokenStorage: TokenStorage(),
  backendConfigStorage: BackendConfigStorage(),
);

class AuditAuth extends AuthProvider {
  AuditAuth()
    : super(
        authRepo: AuthRepository(api: api()),
        tokenStorage: TokenStorage(),
      );
  @override
  UserModel get user => UserModel(
    id: 'user-live',
    email: 'test@example.com',
    fullName: 'Test',
    role: 'customer',
    status: 'active',
    createdAt: DateTime(2026),
    updatedAt: DateTime(2026),
  );
}

class AuditWalletRepository extends WalletRepository {
  double amount = 100;
  AuditWalletRepository() : super(api: api());
  @override
  Future<WalletModel> getWallet(String id) async => WalletModel(
    id: 'wallet',
    userId: id,
    balance: amount,
    currency: 'VND',
    isActive: true,
    createdAt: DateTime(2026),
    updatedAt: DateTime(2026),
  );
  @override
  Future<List<WalletTransactionModel>> getTransactions(
    String id, {
    int offset = 0,
    int limit = 50,
  }) async => [];
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
    'Authoritative resync runs even when the socket appears connected',
    () async {
      final repo = FakeSessionRepository()
        ..balanceResponse = balance(4, 2, warning: false);
      final realtime = FakeRealtimeService()..connected = true;
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      provider.watchTempCartForSession('session-live');
      realtime.balanceHandler!(balance(4, 1));
      await provider.loadBalanceForSession('session-live', fallbackOnly: true);
      expect(provider.balance!.insufficientBalance, isFalse);
      provider.dispose();
    },
  );

  testWidgets('Remote top-up refreshes order-screen wallet and enables retry', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(900, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final repo = AuditWalletRepository();
    final wallet = WalletProvider(repo: repo);
    await wallet.loadWallet('user-live');
    final orders = OrderProvider(
      repo: FakeOrderRepository(lifecycle('payment_failed', 1).order!),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authProvider.overrideWith((_) => AuditAuth()),
          walletProvider.overrideWith((_) => wallet),
          orderProvider.overrideWith((_) => orders),
        ],
        child: const MaterialApp(
          home: OrderDetailScreen(orderId: 'order-live'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    repo.amount =
        60000; // Another device/API, without calling this app's top-up flow.
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(wallet.wallet!.balance, 60000);
    expect(
      tester
          .widget<FilledButton>(
            find.ancestor(
              of: find.text('Thanh toán bằng ví'),
              matching: find.byWidgetPredicate(
                (widget) => widget is FilledButton,
              ),
            ),
          )
          .onPressed,
      isNotNull,
    );
    await tester.pumpWidget(const SizedBox());
  });

  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  for (final unreadable in ['auth_session_v2', 'pending_payment_attempts']) {
    test(
      'Unreadable $unreadable aborts writes without replacing stored data',
      () async {
        final dir = Directory.systemTemp.createTempSync(
          'wallet-read-regression-',
        );
        final values = <String, String>{
          'auth_session_v2': jsonEncode({
            'access_token': 'old',
            'refresh_token': 'old-refresh',
            'user_id': 'user-live',
          }),
          'pending_payment_attempts': jsonEncode({
            'order-uncertain': 'original-key',
          }),
        };
        final before = Map<String, String>.from(values);
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, (call) async {
              final args = call.arguments as Map;
              if (call.method == 'read') {
                if (args['key'] == unreadable) {
                  throw PlatformException(code: 'read-failed');
                }
                return values[args['key']];
              }
              if (call.method == 'write') values[args['key']] = args['value'];
              return null;
            });
        try {
          final store = TokenStorage(
            fallbackFile: File('${dir.path}/auth.json'),
          );
          final operation = unreadable == 'auth_session_v2'
              ? store.updateTokens(
                  accessToken: 'new',
                  refreshToken: 'new-refresh',
                )
              : store.getOrCreatePaymentKey('order-uncertain');
          await expectLater(operation, throwsA(isA<PlatformException>()));
          expect(values, before);
        } finally {
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
              .setMockMethodCallHandler(channel, null);
          dir.deleteSync(recursive: true);
        }
      },
    );
  }

  test(
    'Failed atomic credential write recovers both tokens and preserves pending keys',
    () async {
      final dir = Directory.systemTemp.createTempSync(
        'wallet-auth-regression-',
      );
      final fallback = File('${dir.path}/auth.json');
      final values = <String, String>{
        'access_token': 'old',
        'refresh_token': 'old-refresh',
        'user_id': 'user-live',
        'pending_payment_attempts': jsonEncode({'order-auth': 'original-key'}),
      };
      var fail = true;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            final args = call.arguments as Map;
            if (call.method == 'read') return values[args['key']];
            if (call.method == 'write') {
              if (fail && args['key'] == 'auth_session_v2') {
                throw PlatformException(code: 'write-failed');
              }
              values[args['key']] = args['value'];
            }
            return null;
          });
      try {
        await TokenStorage(
          fallbackFile: fallback,
        ).updateTokens(accessToken: 'new', refreshToken: 'new-refresh');
        final restarted = TokenStorage(fallbackFile: fallback);
        expect(await restarted.getAccessToken(), 'new');
        expect(await restarted.getRefreshToken(), 'new-refresh');
        expect(await restarted.getUserId(), 'user-live');
        expect(
          await restarted.getOrCreatePaymentKey('order-auth'),
          'original-key',
        );
        fail = false;
        await restarted.updateTokens(
          accessToken: 'latest',
          refreshToken: 'latest-refresh',
        );
        expect(
          await TokenStorage(fallbackFile: fallback).getAccessToken(),
          'latest',
        );
        expect(
          await restarted.getOrCreatePaymentKey('order-auth'),
          'original-key',
        );
      } finally {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null);
        dir.deleteSync(recursive: true);
      }
    },
  );

  test(
    'Concurrent payment keys and token rotation do not overwrite each other',
    () async {
      final dir = Directory.systemTemp.createTempSync(
        'wallet-race-regression-',
      );
      final fallback = File('${dir.path}/auth.json');
      final values = <String, String>{
        'access_token': 'old',
        'refresh_token': 'old-refresh',
        'user_id': 'user-live',
        'pending_payment_attempts': '{}',
      };
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            final args = call.arguments as Map;
            await Future<void>.delayed(const Duration(milliseconds: 1));
            if (call.method == 'read') return values[args['key']];
            if (call.method == 'write') {
              values[args['key']] = args['value'];
              return null;
            }
            return null;
          });
      try {
        final store = TokenStorage(fallbackFile: fallback);
        await Future.wait([
          store.updateTokens(accessToken: 'new', refreshToken: 'new-refresh'),
          store.getOrCreatePaymentKey('order-a'),
          TokenStorage(fallbackFile: fallback).getOrCreatePaymentKey('order-b'),
        ]);
        expect(await store.getAccessToken(), 'new');
        expect(await store.getRefreshToken(), 'new-refresh');
        final attempts = jsonDecode(values['pending_payment_attempts']!) as Map;
        expect(attempts.keys, containsAll(['order-a', 'order-b']));
      } finally {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null);
        dir.deleteSync(recursive: true);
      }
    },
  );

  test(
    'Partial secure write preserves the payment key across storage restart',
    () async {
      final dir = Directory.systemTemp.createTempSync(
        'wallet-storage-regression-',
      );
      final fallback = File('${dir.path}/fallback.json');
      final values = <String, String>{
        'access_token': 'token',
        'user_id': 'user-live',
      };
      var fail = true;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            final args = call.arguments as Map;
            if (call.method == 'read') return values[args['key']];
            if (call.method == 'write') {
              if (fail && args['key'] == 'pending_payment_attempts') {
                throw PlatformException(code: 'write-failed');
              }
              values[args['key']] = args['value'];
              return null;
            }
            return null;
          });
      try {
        final store = TokenStorage(fallbackFile: fallback);
        {
          final key = await store.getOrCreatePaymentKey('order-partial');
          fail = false;
          expect(
            await TokenStorage(
              fallbackFile: fallback,
            ).getOrCreatePaymentKey('order-partial'),
            key,
          );
          expect(await store.getAccessToken(), 'token');
        }
      } finally {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null);
        dir.deleteSync(recursive: true);
      }
    },
  );
}

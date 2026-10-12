import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/core/network/api_client.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';
import 'package:smart_vending_app/core/storage/token_storage.dart';
import 'package:smart_vending_app/features/orders/data/models/order_model.dart';
import 'package:smart_vending_app/features/orders/data/repositories/order_repository.dart';
import 'package:smart_vending_app/features/orders/presentation/providers/order_provider.dart';

import 'session_lifecycle_test.dart' show lifecycle;

class RetryRepository extends OrderRepository {
  final keys = <String>[];
  final orderIds = <String>[];
  AppException? failure;
  Completer<void>? pending;
  RetryRepository()
    : super(
        api: ApiClient(
          tokenStorage: TokenStorage(),
          backendConfigStorage: BackendConfigStorage(),
        ),
      );

  @override
  Future<({OrderModel order, double walletBalanceAfter})> payOrder(
    String orderId, {
    required String idempotencyKey,
  }) async {
    keys.add(idempotencyKey);
    orderIds.add(orderId);
    if (pending != null) await pending!.future;
    if (failure != null) throw failure!;
    return (
      order: lifecycle('completed', 4).order!,
      walletBalanceAfter: 88000.0,
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  final persisted = <String, String>{};
  late Directory storageDirectory;
  TokenStorage storage() =>
      TokenStorage(fallbackFile: File('${storageDirectory.path}/auth.json'));
  setUp(() {
    storageDirectory = Directory.systemTemp.createTempSync(
      'payment-retry-tests-',
    );
    persisted.clear();
    persisted["user_id"] = "test-user";
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          final arguments = call.arguments as Map;
          final key = arguments['key'] as String;
          switch (call.method) {
            case 'read':
              return persisted[key];
            case 'write':
              persisted[key] = arguments['value'] as String;
              return null;
            case 'delete':
              persisted.remove(key);
              return null;
            default:
              throw UnsupportedError(call.method);
          }
        });
  });
  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    storageDirectory.deleteSync(recursive: true);
  });

  test(
    'Network uncertainty and app restart reuse the same persisted attempt',
    () async {
      final repo = RetryRepository()..failure = const TimeoutException();
      final first = OrderProvider(repo: repo, paymentStorage: storage());
      expect(await first.payOrder('order-live'), isFalse);
      final key = repo.keys.single;
      expect(persisted['pending_payment_attempts'], contains(key));
      first.dispose();
      final restarted = OrderProvider(repo: repo, paymentStorage: storage());
      repo.failure = null;
      expect(await restarted.payOrder('order-live'), isTrue);
      expect(repo.keys, [key, key]);
      expect(repo.orderIds, ['order-live', 'order-live']);
      expect(restarted.selectedOrder!.paymentStatus, 'paid');
      expect(persisted['pending_payment_attempts'], '{}');
      restarted.dispose();
    },
  );

  test(
    'Definitive insufficient funds ends an attempt; top-up retry uses a new key',
    () async {
      final repo = RetryRepository()
        ..failure = const ApiException(
          message: 'Insufficient wallet balance.',
          statusCode: 400,
        );
      final provider = OrderProvider(repo: repo, paymentStorage: storage());
      expect(await provider.payOrder('order-live'), isFalse);
      expect(persisted['pending_payment_attempts'], '{}');
      repo.failure = null;
      expect(await provider.payOrder('order-live'), isTrue);
      expect(repo.keys[0], isNot(repo.keys[1]));
      expect(repo.orderIds, ['order-live', 'order-live']);
      provider.dispose();
    },
  );

  test(
    'Duplicate taps send one request; server failures retain the key',
    () async {
      final repo = RetryRepository()
        ..pending = Completer<void>()
        ..failure = const ApiException(
          message: 'Server unavailable',
          statusCode: 503,
        );
      final provider = OrderProvider(repo: repo, paymentStorage: storage());
      final first = provider.payOrder('order-live');
      expect(await provider.payOrder('order-live'), isFalse);
      for (var i = 0; repo.keys.isEmpty && i < 100; i++) {
        await Future<void>.delayed(const Duration(milliseconds: 10));
      }
      expect(repo.keys, hasLength(1));
      repo.pending!.complete();
      expect(await first, isFalse);
      repo.pending = null;
      repo.failure = null;
      expect(await provider.payOrder('order-live'), isTrue);
      expect(repo.keys[0], repo.keys[1]);
      provider.dispose();
    },
  );

  test(
    'In-flight conflicts retain the key; recorded business conflicts end it',
    () async {
      final repo = RetryRepository()
        ..failure = const ApiException(
          message: 'Request still processing',
          statusCode: 409,
          errorCode: 'REQUEST_IN_PROGRESS',
        );
      final provider = OrderProvider(repo: repo, paymentStorage: storage());
      expect(await provider.payOrder('order-live'), isFalse);
      final original = repo.keys.single;
      expect(persisted['pending_payment_attempts'], contains(original));
      repo.failure = const ApiException(
        message: 'Wallet is not active.',
        statusCode: 409,
      );
      expect(await provider.payOrder('order-live'), isFalse);
      expect(repo.keys.last, original);
      expect(persisted['pending_payment_attempts'], '{}');
      repo.failure = null;
      expect(await provider.payOrder('order-live'), isTrue);
      expect(repo.keys.last, isNot(original));
      provider.dispose();
    },
  );
}

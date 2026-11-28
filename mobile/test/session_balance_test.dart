import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import 'package:smart_vending_app/core/errors/api_error_parser.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_balance_model.dart';
import 'package:smart_vending_app/features/sessions/data/services/session_cart_realtime_service.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/session_balance_banner.dart';

import 'session_cart_live_test.dart'
    show FakeSessionRepository, FakeRealtimeService;
import 'session_realtime_transport_test.dart'
    show MemoryBackendStorage, MemoryTokenStorage;

SessionBalanceModel balance(
  int cartVersion,
  int walletVersion, {
  bool warning = true,
  String session = 'session-live',
}) => SessionBalanceModel.fromJson({
  'session_id': session,
  'cart_version': cartVersion,
  'wallet_version': walletVersion,
  'wallet_balance': warning ? '50000.00' : '70000.00',
  'cart_total': '60000.00',
  'shortfall_amount': warning ? '10000.00' : '0.00',
  'insufficient_balance': warning,
});

Map<String, dynamic> data(SessionBalanceModel value) => {
  'session_id': value.sessionId,
  'cart_version': value.cartVersion,
  'wallet_version': value.walletVersion,
  'wallet_balance': value.walletBalance,
  'cart_total': value.cartTotal,
  'shortfall_amount': value.shortfallAmount,
  'insufficient_balance': value.insufficientBalance,
};

void main() {
  test(
    'Independent cart and wallet versions reject duplicates and out-of-order events',
    () async {
      final repo = FakeSessionRepository();
      final realtime = FakeRealtimeService();
      final provider = SessionProvider(repo: repo, realtimeService: realtime);
      try {
        provider.watchTempCartForSession('session-live');
        realtime.balanceHandler!(balance(2, 1));
        expect(provider.balance!.insufficientBalance, isTrue);
        realtime.balanceHandler!(balance(3, 1, warning: false)); // Return.
        expect(provider.balance!.insufficientBalance, isFalse);
        realtime.balanceHandler!(balance(2, 1));
        realtime.balanceHandler!(
          balance(3, 1),
        ); // Duplicate cannot reinstate warning.
        expect(provider.balance!.insufficientBalance, isFalse);
        realtime.balanceHandler!(balance(4, 1)); // Pickup.
        realtime.balanceHandler!(
          balance(4, 2, warning: false),
        ); // Top-up; same cart version.
        realtime.balanceHandler!(
          balance(5, 1),
        ); // Newer cart, stale wallet is inconsistent.
        realtime.balanceHandler!(
          balance(3, 3),
        ); // Newer wallet, stale cart is inconsistent.
        expect(provider.balance!.cartVersion, 4);
        expect(provider.balance!.walletVersion, 2);
        expect(provider.balance!.insufficientBalance, isFalse);
        expect(
          provider.localCartVersion,
          isNull,
        ); // Warning updates never mutate TempCart.
        repo.balanceResponse = balance(5, 3, warning: false);
        realtime.connected = false;
        await provider.loadBalanceForSession(
          'session-live',
          fallbackOnly: true,
        );
        expect(provider.balance!.cartVersion, 5);
        realtime.balanceHandler!(balance(4, 2));
        expect(provider.balance!.walletVersion, 3);
        provider.watchTempCartForSession('session-other');
        realtime.balanceHandler!(balance(99, 99));
        expect(provider.balance, isNull);
      } finally {
        provider.dispose();
      }
    },
  );

  test(
    'Socket reconnect recovers a missed top-up with unchanged cart version',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final sockets = <WebSocket>[];
      final warned = Completer<void>();
      final recovered = Completer<void>();
      var connections = 0;
      final listener = server.listen((request) async {
        final attempt = ++connections;
        final socket = await WebSocketTransformer.upgrade(request);
        sockets.add(socket);
        socket.listen((raw) {
          final message = jsonDecode(raw.toString());
          if (message['type'] != 'authenticate') return;
          expect(message['include_balance'], isTrue);
          socket.add(jsonEncode({'type': 'temp_cart.connected'}));
          socket.add(
            jsonEncode({
              'type': 'session.balance.snapshot',
              'data': data(balance(4, attempt, warning: attempt == 1)),
            }),
          );
          if (attempt == 2) {
            socket.add(
              jsonEncode({
                'type': 'session.balance',
                'data': data(balance(4, 1)),
              }),
            );
            socket.add(
              jsonEncode({
                'type': 'session.balance',
                'data': data(balance(4, 2)),
              }),
            );
          }
        });
      });
      final service = SessionCartRealtimeService(
        tokenStorage: MemoryTokenStorage(),
        backendConfigStorage: MemoryBackendStorage(
          'http://127.0.0.1:${server.port}',
        ),
      );
      final provider = SessionProvider(
        repo: FakeSessionRepository(),
        realtimeService: service,
      );
      provider.addListener(() {
        if (provider.balance?.walletVersion == 1 && !warned.isCompleted) {
          warned.complete();
        }
        if (provider.balance?.walletVersion == 2 && !recovered.isCompleted) {
          recovered.complete();
        }
      });
      try {
        provider.watchTempCartForSession('session-live');
        await warned.future.timeout(const Duration(seconds: 4));
        await sockets.first.close();
        await recovered.future.timeout(const Duration(seconds: 6));
        await Future<void>.delayed(const Duration(milliseconds: 100));
        expect(provider.balance!.insufficientBalance, isFalse);
        expect(provider.balance!.cartVersion, 4);
        expect(connections, 2);
      } finally {
        provider.dispose();
        for (final socket in sockets) {
          await socket.close();
        }
        await listener.cancel();
        await server.close(force: true);
      }
    },
  );

  testWidgets(
    'Banner renders authoritative amounts and disappears without dialogs',
    (tester) async {
      Future<void> show(SessionBalanceModel value) => tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SessionBalanceBanner(balance: value, onTopUp: () {}),
          ),
        ),
      );
      await show(balance(1, 1));
      expect(find.text('Nạp tiền vào ví'), findsOneWidget);
      expect(find.text('Số tiền cần nạp thêm: 10.000 đ'), findsOneWidget);
      expect(find.textContaining('50.000 đ'), findsOneWidget);
      expect(find.textContaining('60.000 đ'), findsOneWidget);
      expect(find.textContaining('10.000 đ'), findsOneWidget);
      expect(find.byType(AlertDialog), findsNothing);
      await show(balance(1, 2, warning: false));
      expect(find.textContaining('Số tiền cần nạp thêm'), findsNothing);
    },
  );

  testWidgets('Banner trusts backend shortfall and warning flag', (
    tester,
  ) async {
    Future<void> show({required bool warning}) => tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SessionBalanceBanner(
            balance: SessionBalanceModel(
              sessionId: 'session-live',
              cartVersion: 1,
              walletVersion: 1,
              walletBalance: 50000,
              cartTotal: 60000,
              // Intentionally distinct: the widget must not subtract amounts.
              shortfallAmount: 12345,
              insufficientBalance: warning,
            ),
            onTopUp: () {},
          ),
        ),
      ),
    );
    await show(warning: true);
    expect(find.text('Số tiền cần nạp thêm: 12.345 đ'), findsOneWidget);
    await show(warning: false);
    expect(find.textContaining('Số tiền cần nạp thêm'), findsNothing);
    expect(find.text('Nạp tiền vào ví'), findsNothing);
  });

  testWidgets('Vietnamese banner wraps at 320px and 1.5x text scale', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    var topUps = 0;
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.light,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(1.5)),
          child: child!,
        ),
        home: Scaffold(
          body: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 24),
            child: SessionBalanceBanner(
              balance: const SessionBalanceModel(
                sessionId: 'session-live',
                cartVersion: 1,
                walletVersion: 1,
                walletBalance: 20000,
                cartTotal: 27000,
                shortfallAmount: 7000,
                insufficientBalance: true,
              ),
              onTopUp: () => topUps++,
            ),
          ),
        ),
      ),
    );
    expect(find.text('Số tiền cần nạp thêm: 7.000 đ'), findsOneWidget);
    expect(find.text('Số dư ví: 20.000 đ'), findsOneWidget);
    expect(find.text('Tổng tiền giỏ hàng: 27.000 đ'), findsOneWidget);
    expect(
      find.text(
        'Vui lòng nạp thêm tiền vào ví trước khi thanh toán. Trong khi mua sắm, bạn cũng có thể trả lại sản phẩm để giảm tổng tiền giỏ hàng.',
      ),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
    final button = find.widgetWithText(TextButton, 'Nạp tiền vào ví');
    await tester.ensureVisible(button);
    await tester.tap(button);
    expect(topUps, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Missing wallet balance uses Vietnamese unavailable text', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SessionBalanceBanner(
            balance: const SessionBalanceModel(
              sessionId: 'session-live',
              cartVersion: 1,
              walletVersion: 1,
              walletBalance: null,
              cartTotal: 27000,
              shortfallAmount: 27000,
              insufficientBalance: true,
            ),
            onTopUp: () {},
          ),
        ),
      ),
    );
    expect(find.text('Số dư ví: Chưa có thông tin'), findsOneWidget);
    expect(find.text('Số dư ví: 0 đ'), findsNothing);
  });

  test(
    'Unlock error codes render Vietnamese instructions and Backend thresholds',
    () {
      for (final code in [
        'INSUFFICIENT_BALANCE_TO_UNLOCK',
        'WALLET_NOT_FOUND',
        'UNPAID_ORDER_EXISTS',
      ]) {
        final request = RequestOptions(path: '/sessions/request-unlock');
        final parsed = ApiErrorParser.parse(
          DioException(
            requestOptions: request,
            type: DioExceptionType.badResponse,
            response: Response(
              requestOptions: request,
              statusCode: 409,
              data: {
                'error': {
                  'code': code,
                  'message': 'backend message',
                  'details': {'balance': '49999', 'required': '60000'},
                },
              },
            ),
          ),
        );
        expect(parsed.errorCode, code);
        expect(parsed.message, contains('nạp tiền'));
        if (code == 'INSUFFICIENT_BALANCE_TO_UNLOCK') {
          expect(parsed.message, contains('60.000 đ'));
        }
      }
    },
  );
}

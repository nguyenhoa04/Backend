import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/app/router/home_screen.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import 'package:smart_vending_app/core/errors/api_error_parser.dart';
import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/widgets/admin_action_grid.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/widgets/admin_stat_row.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/qr_scan/data/repositories/registration_qr_repository.dart';
import 'package:smart_vending_app/features/qr_scan/presentation/providers/qr_scan_provider.dart';
import 'package:smart_vending_app/features/qr_scan/presentation/screens/qr_result_screen.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/providers/session_provider.dart';
import 'package:smart_vending_app/features/wallet/data/models/wallet_model.dart';

import 'helpers/debt_fakes.dart';
import 'home_screen_session_test.dart'
    show HomeAuth, HomeWallet, HomeRepository, HomeOrders, session;
import 'session_cart_live_test.dart' show FakeRealtimeService;

class VietnameseAuth extends HomeAuth {
  @override
  bool get isLoggedIn => true;
}

class VietnameseWallet extends HomeWallet {
  @override
  WalletModel get wallet => WalletModel(
    id: 'wallet-live',
    userId: 'user-live',
    balance: 20000,
    currency: 'VND',
    isActive: true,
    createdAt: DateTime(2026),
    updatedAt: DateTime(2026),
  );
}

class UnlockRepository extends HomeRepository {
  String? requestedCabinet;
  UnlockRepository() {
    current = null;
  }
  @override
  Future<SessionModel?> requestUnlock(String cabinetCode) async {
    requestedCabinet = cabinetCode;
    return session(status: 'authorized');
  }
}

void smallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(320, 720);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget scaled(BuildContext context, Widget? child) => MediaQuery(
  data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(1.5)),
  child: child!,
);

void main() {
  test('Vietnamese formatting and display labels preserve raw identifiers', () {
    expect(AppVi.money(20000), '20.000 đ');
    expect(AppVi.money(0), '0 đ');
    expect(AppVi.number(1234.5, decimals: 2), '1.234,50');
    expect(
      AppVi.dateFormat('MMMM yyyy').format(DateTime(2026, 10)),
      'tháng 10 2026',
    );
    expect(AppVi.status('partially_paid'), 'Thanh toán một phần');
    expect(AppVi.status('review_required'), 'Cần xác minh');
    expect(AppVi.debtStatus('OPEN'), 'Chưa thanh toán');
    expect(AppVi.status('APPROVED'), 'Đã phê duyệt');
    expect(AppVi.status('effective'), 'Có hiệu lực');
    expect(AppVi.status('closed'), 'Đã đóng');
    expect(AppVi.status('locked'), 'Đã khóa');
    expect(AppVi.status('UNRECOGNIZED_INTERNAL_CODE'), 'Chưa xác định');
    expect(
      AppVi.transactionDescription(
        'Wallet payment for order ORD-123',
        'purchase',
      ),
      'Thanh toán bằng ví cho đơn ORD-123',
    );
    expect(
      AppVi.transactionDescription('Gift from Alex', 'topup'),
      'Gift from Alex',
    );
  });

  test('API errors are Vietnamese while codes and details remain unchanged', () {
    final options = RequestOptions(path: '/payments/orders/order-1/pay');
    final error = ApiErrorParser.parse(
      DioException(
        requestOptions: options,
        type: DioExceptionType.badResponse,
        response: Response(
          requestOptions: options,
          statusCode: 409,
          data: {
            'error': {
              'code': 'http_409',
              'message':
                  'Request with this Idempotency-Key is already being processed.',
              'details': {'order_id': 'order-1'},
            },
          },
        ),
      ),
    );
    expect(error.errorCode, 'REQUEST_IN_PROGRESS');
    expect(error.details, {'order_id': 'order-1'});
    expect(error.message, 'Yêu cầu đang được xử lý. Vui lòng chờ rồi thử lại.');
    expect(
      AppVi.errorMessage('SQL error with internal details'),
      'Không thể hoàn tất yêu cầu. Vui lòng thử lại.',
    );
  });

  testWidgets(
    'Home QR card and all tabs work at 320px with 1.5x Vietnamese text',
    (tester) async {
      smallScreen(tester);
      final repo = UnlockRepository();
      final sessions = SessionProvider(
        repo: repo,
        realtimeService: FakeRealtimeService(),
      );
      final router = GoRouter(
        initialLocation: '/',
        overridePlatformDefaultLocation: true,
        routes: [
          GoRoute(path: '/', builder: (_, _) => const HomeScreen()),
          for (final path in [
            '/qr-scan',
            '/sessions',
            '/wallet',
            '/orders',
            '/profile',
            '/topup',
          ])
            GoRoute(
              path: path,
              builder: (_, _) => Scaffold(body: Text('Đích $path')),
            ),
        ],
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => VietnameseAuth()),
            walletProvider.overrideWith((ref) => VietnameseWallet()),
            orderProvider.overrideWith((ref) => HomeOrders()),
            sessionProvider.overrideWith((ref) => sessions),
            debtProvider.overrideWith(
              (ref) => DebtProvider(
                repository: FakeDebtRepository()
                  ..response = debtSummaryJson(
                    debt: 0,
                    wallet: 20000,
                    enabled: false,
                  ),
              ),
            ),
          ],
          child: MaterialApp.router(
            theme: AppTheme.light,
            builder: scaled,
            routerConfig: router,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Số dư ví'), findsOneWidget);
      expect(find.text('20.000 đ'), findsOneWidget);
      expect(find.textContaining('Chào buổi'), findsOneWidget);
      final title = find.text('Quét mã QR để mở tủ');
      await tester.ensureVisible(title);
      expect(find.text('Chạm để quét mã và bắt đầu mua sắm'), findsOneWidget);
      expect(tester.takeException(), isNull);
      final card = find
          .ancestor(of: title, matching: find.byType(GestureDetector))
          .first;
      // Tap padding, not just the title/icon: the entire card is the hit target.
      await tester.tapAt(tester.getRect(card).topLeft + const Offset(5, 5));
      await tester.pumpAndSettle();
      expect(find.text('Đích /qr-scan'), findsOneWidget);
      router.pop();
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Chưa có hoạt động'));
      expect(
        find.text('Quét mã QR trên tủ để bắt đầu lần mua sắm đầu tiên'),
        findsOneWidget,
      );
      final destinations = tester.widgetList<NavigationDestination>(
        find.byType(NavigationDestination),
      );
      expect(destinations.map((d) => d.label).toList(), [
        'Trang chủ',
        'Phiên mua sắm',
        'Ví',
        'Đơn hàng',
        'Tài khoản',
      ]);
      for (final pair in [
        (1, '/sessions'),
        (2, '/wallet'),
        (3, '/orders'),
        (4, '/profile'),
      ]) {
        await tester.tap(find.byType(NavigationDestination).at(pair.$1));
        await tester.pumpAndSettle();
        expect(find.text('Đích ${pair.$2}'), findsOneWidget);
        router.pop();
        await tester.pumpAndSettle();
      }
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets(
    'Vietnamese QR confirmation preserves canonical cabinet unlock request',
    (tester) async {
      smallScreen(tester);
      final repo = UnlockRepository();
      final sessions = SessionProvider(
        repo: repo,
        realtimeService: FakeRealtimeService(),
      );
      final scanner = QrScanProvider(
        registrationRepo: RegistrationQrRepository(api: testApi()),
      );
      final parsed = scanner.handleScan(
        'smartvending://qr?type=cabinet_access&cabinet_code=CAB-TEST-001',
      );
      expect(parsed.cabinetCode, 'CAB-TEST-001');
      final router = GoRouter(
        initialLocation: '/qr-scan/result',
        overridePlatformDefaultLocation: true,
        routes: [
          GoRoute(
            path: '/qr-scan/result',
            builder: (_, _) => const QrResultScreen(),
          ),
          GoRoute(
            path: '/qr-scan',
            builder: (_, _) => const Scaffold(body: Text('Quét mã QR')),
          ),
          GoRoute(
            path: '/home',
            builder: (_, _) =>
                const Scaffold(body: Text('Đã gửi yêu cầu mở tủ')),
          ),
        ],
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => VietnameseAuth()),
            sessionProvider.overrideWith((ref) => sessions),
            qrScanProvider.overrideWith((ref) => scanner),
          ],
          child: MaterialApp.router(
            theme: AppTheme.light,
            builder: scaled,
            routerConfig: router,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Mở tủ'), findsOneWidget);
      expect(find.text('CAB-TEST-001'), findsOneWidget);
      final action = find.text('Yêu cầu mở khóa tủ');
      await tester.ensureVisible(action);
      await tester.tap(action);
      await tester.pumpAndSettle();
      expect(repo.requestedCabinet, 'CAB-TEST-001');
      // Keep the request/session contract covered independently of the existing
      // clear()-then-navigation race (also reproduced with the baseline screen).
      expect(sessions.currentSession?.status, 'authorized');
      expect(scanner.hasResult, isFalse);
      expect(scanner.error, isNull);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      router.dispose();
    },
  );

  testWidgets('Vietnamese admin actions wrap at 320px and 1.5x scale', (
    tester,
  ) async {
    smallScreen(tester);
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.light,
        builder: scaled,
        home: Scaffold(
          body: ListView(
            padding: const EdgeInsets.all(24),
            children: const [
              AdminStatRow(cabinets: []),
              AdminActionGrid(cabinets: []),
            ],
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('Quét mã QR'),
      150,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Quản lý danh mục'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}

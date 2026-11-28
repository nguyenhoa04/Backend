import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/app/theme/app_theme.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/features/admin_sessions/data/admin_session_repository.dart';
import 'package:smart_vending_app/features/admin_sessions/presentation/admin_session_provider.dart';
import 'package:smart_vending_app/features/admin_sessions/presentation/admin_sessions_screen.dart';
import 'helpers/debt_fakes.dart';
import 'home_screen_session_test.dart' show HomeAuth;

class AdminAuth extends HomeAuth {
  @override
  UserModel get user {
    final old = super.user;
    return UserModel(
      id: old.id,
      email: old.email,
      fullName: old.fullName,
      role: 'admin',
      status: 'active',
      createdAt: old.createdAt,
      updatedAt: old.updatedAt,
    );
  }
}

AdminSession row({
  String? reset,
  bool financial = false,
  bool demoDelete = false,
}) => AdminSession({
  'id': 'session-reset',
  'session_code': 'SES-RESET',
  'user_id': 'customer-1',
  'cabinet_id': 'cabinet-1',
  'cabinet_code': 'CAB-1',
  'status': reset == 'COMPLETED' ? 'cancelled' : 'pending_checkout',
  'checkout_state': reset == null ? 'review_required' : 'reset_pending',
  'created_at': '2026-10-29T00:00:00Z',
  'financial_records': financial ? ['orders'] : <String>[],
  'hard_delete_enabled': demoDelete,
  'reset': reset == null
      ? null
      : {
          'operation_id': 'operation-1',
          'state': reset,
          'gateway_error': 'Offline gateway',
        },
  'hardware': {
    'door_state': 'closed',
    'lock_state': 'locked',
    'received_at': '2026-10-29T00:00:00Z',
  },
});

class FakeAdminSessions extends AdminSessionRepository {
  FakeAdminSessions() : super(api: testApi());
  AdminSession current = row();
  int resetCalls = 0, deleteCalls = 0, listCalls = 0, getCalls = 0;
  Object? resetError;
  Map<String, dynamic>? confirmation;
  Completer<Map<String, dynamic>>? pendingReset;
  Future<AdminSessionPage> Function()? pendingList;
  @override
  Future<AdminSessionPage> list({int offset = 0}) async {
    listCalls++;
    return pendingList != null
        ? pendingList!()
        : AdminSessionPage([current], 1);
  }

  @override
  Future<AdminSession> get(String id) async {
    getCalls++;
    return current;
  }

  @override
  Future<Map<String, dynamic>> reset(
    String id,
    Map<String, dynamic> data,
  ) async {
    resetCalls++;
    if (resetError != null) throw resetError!;
    confirmation = data;
    current = row(reset: 'RESET_PENDING');
    return pendingReset != null
        ? pendingReset!.future
        : {'operation_id': 'operation-1', 'state': 'RESET_PENDING'};
  }

  @override
  Future<void> hardDelete(String id, Map<String, dynamic> data) async {
    deleteCalls++;
  }
}

Future<void> mount(
  WidgetTester tester,
  FakeAdminSessions repository, {
  bool admin = true,
  bool narrow = false,
}) async {
  if (narrow) {
    tester.view.physicalSize = const Size(320, 720);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
  }
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authProvider.overrideWith((ref) => admin ? AdminAuth() : HomeAuth()),
        adminSessionProvider.overrideWith(
          (ref) => AdminSessionProvider(repository: repository),
        ),
      ],
      child: MaterialApp(
        theme: AppTheme.light,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(narrow ? 1.5 : 1)),
          child: child!,
        ),
        home: const AdminSessionsScreen(),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> expand(WidgetTester tester) async {
  await tester.tap(find.text('SES-RESET'));
  await tester.pumpAndSettle();
}

Future<void> fillConfirmation(WidgetTester tester) async {
  await tester.ensureVisible(find.byKey(const Key('reset-reason')));
  await tester.pumpAndSettle();
  await tester.enterText(
    find.byKey(const Key('reset-reason')),
    'Kiểm thử phiên bị kẹt',
  );
  await tester.ensureVisible(find.byKey(const Key('reset-session-code')));
  await tester.pumpAndSettle();
  await tester.enterText(
    find.byKey(const Key('reset-session-code')),
    'SES-RESET',
  );
  await tester.pumpAndSettle();
}

void main() {
  test(
    'Repository preserves admin reset API contract and explicit confirmations',
    () async {
      final api = RecordingApi();
      api.respond = (path, data, query) async => path == '/admin/sessions'
          ? {
              'items': [row().data],
              'total': 1,
            }
          : {'operation_id': 'operation-1', 'state': 'RESET_PENDING'};
      final repo = AdminSessionRepository(api: api);
      expect((await repo.list()).items.single.id, 'session-reset');
      const confirmation = {
        'reason': 'TEST ONLY reason',
        'confirm_session_code': 'SES-RESET',
      };
      await repo.reset('session-reset', confirmation);
      expect(api.calls.last.path, '/admin/sessions/session-reset/reset');
      expect(api.calls.last.data, confirmation);
      await repo.hardDelete('session-reset', confirmation);
      expect(api.calls.last.path, '/admin/sessions/session-reset/hard-delete');
      expect((api.calls.last.data as Map)['confirm_hard_delete'], isTrue);
    },
  );

  testWidgets('Only admins can list or reset sessions', (tester) async {
    final repo = FakeAdminSessions();
    await mount(tester, repo, admin: false);
    expect(
      find.text('Chỉ quản trị viên được hủy và đặt lại phiên.'),
      findsOneWidget,
    );
    expect(repo.listCalls, 0);
    expect(repo.resetCalls, 0);
  });

  testWidgets(
    'Confirmation is explicit and pending never displays false completion',
    (tester) async {
      final repo = FakeAdminSessions();
      await mount(tester, repo);
      await expand(tester);
      await tester.tap(find.text('Hủy và đặt lại phiên'));
      await tester.pumpAndSettle();
      expect(repo.resetCalls, 0);
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Gửi yêu cầu đặt lại'),
            )
            .onPressed,
        isNull,
      );
      await tester.enterText(
        find.byKey(const Key('reset-reason')),
        'Phiên bị kẹt',
      );
      await tester.enterText(
        find.byKey(const Key('reset-session-code')),
        'WRONG',
      );
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Gửi yêu cầu đặt lại'),
            )
            .onPressed,
        isNull,
      );
      await fillConfirmation(tester);
      await tester.tap(find.text('Gửi yêu cầu đặt lại'));
      await tester.pumpAndSettle();
      expect(repo.resetCalls, 1);
      expect(repo.confirmation!['confirm_session_code'], 'SES-RESET');
      expect(find.textContaining('ĐANG CHỜ PI XÁC NHẬN'), findsOneWidget);
      expect(
        find.text('Pi đã xác nhận đặt lại. Lịch sử phiên được giữ nguyên.'),
        findsNothing,
      );
      expect(find.text('Xóa cứng phiên demo'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('Financial records disable reset and preserve the detail view', (
    tester,
  ) async {
    final repo = FakeAdminSessions()..current = row(financial: true);
    await mount(tester, repo);
    await expand(tester);
    expect(
      tester
          .widget<FilledButton>(
            find
                .ancestor(
                  of: find.text('Hủy và đặt lại phiên'),
                  matching: find.byWidgetPredicate(
                    (widget) => widget is FilledButton,
                  ),
                )
                .first,
          )
          .onPressed,
      isNull,
    );
    expect(find.textContaining('phiên có đơn hàng'), findsOneWidget);
    expect(repo.resetCalls, 0);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'Local-demo hard delete requires a second independent confirmation',
    (tester) async {
      final repo = FakeAdminSessions()
        ..current = row(reset: 'COMPLETED', demoDelete: true);
      await mount(tester, repo);
      await expand(tester);
      await tester.tap(find.text('Xóa cứng phiên demo'));
      await tester.pumpAndSettle();
      await fillConfirmation(tester);
      await tester.tap(find.text('Tiếp tục xóa cứng'));
      await tester.pumpAndSettle();
      expect(find.text('Xác nhận lần hai: xóa cứng?'), findsOneWidget);
      expect(repo.deleteCalls, 0);
      await tester.tap(find.text('Hủy'));
      await tester.pumpAndSettle();
      expect(repo.deleteCalls, 0);
      await tester.tap(find.text('Xóa cứng phiên demo'));
      await tester.pumpAndSettle();
      await fillConfirmation(tester);
      await tester.tap(find.text('Tiếp tục xóa cứng'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Xác nhận xóa cứng'));
      await tester.pumpAndSettle();
      expect(repo.deleteCalls, 1);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  test(
    'Concurrent duplicate clicks send one request; offline ACK stays pending',
    () async {
      final repo = FakeAdminSessions()..pendingReset = Completer();
      final provider = AdminSessionProvider(repository: repo);
      await provider.load();
      final first = provider.reset(provider.items.single, {
        'reason': 'TEST ONLY',
        'confirm_session_code': 'SES-RESET',
      });
      expect(await provider.reset(provider.items.single, {}), isNull);
      repo.pendingReset!.complete({
        'operation_id': 'operation-1',
        'state': 'RESET_PENDING',
      });
      await first;
      expect(repo.resetCalls, 1);
      expect(provider.items.single.pending, isTrue);
      expect(provider.items.single.resetComplete, isFalse);
      provider.dispose();
    },
  );

  test(
    'A delayed old refresh cannot erase a confirmed pending reset',
    () async {
      final repo = FakeAdminSessions();
      final provider = AdminSessionProvider(repository: repo);
      await provider.load();
      final oldRead = Completer<AdminSessionPage>();
      repo.pendingList = () => oldRead.future;
      final refresh = provider.load(silent: true);
      repo.pendingList = null;
      await provider.reset(provider.items.single, {
        'reason': 'TEST ONLY',
        'confirm_session_code': 'SES-RESET',
      });
      oldRead.complete(AdminSessionPage([row()], 1));
      await refresh;
      expect(provider.items.single.pending, isTrue);
      provider.dispose();
    },
  );

  testWidgets('Reset details and confirmation wrap at 320px and 1.5x text', (
    tester,
  ) async {
    final repo = FakeAdminSessions();
    await mount(tester, repo, narrow: true);
    await expand(tester);
    final action = find.text('Hủy và đặt lại phiên');
    await tester.ensureVisible(action);
    await tester.pumpAndSettle();
    await tester.tap(action);
    await tester.pumpAndSettle();
    await fillConfirmation(tester);
    expect(tester.takeException(), isNull);
    final cancel = find.widgetWithText(TextButton, 'Hủy');
    await tester.ensureVisible(cancel);
    await tester.pumpAndSettle();
    await tester.tap(cancel);
    await tester.pumpAndSettle();
    expect(repo.resetCalls, 0);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
  test('Transport failure never infers a successful reset', () async {
    final repo = FakeAdminSessions()..resetError = const NetworkException();
    final provider = AdminSessionProvider(repository: repo);
    await provider.load();
    final response = await provider.reset(provider.items.single, {
      'reason': 'TEST ONLY',
      'confirm_session_code': 'SES-RESET',
    });
    expect(response, isNull);
    expect(provider.error, contains('kết nối'));
    expect(provider.items.single.resetComplete, isFalse);
    expect(provider.submitting, isFalse);
    provider.dispose();
  });

  testWidgets(
    'One confirmed reset automatically becomes Da huy after Pi ACK without a second click',
    (tester) async {
      final repo = FakeAdminSessions();
      await mount(tester, repo);
      await expand(tester);
      await tester.tap(find.text('Hủy và đặt lại phiên'));
      await tester.pumpAndSettle();
      await fillConfirmation(tester);
      await tester.tap(find.text('Gửi yêu cầu đặt lại'));
      await tester.pumpAndSettle();
      expect(repo.resetCalls, 1);
      expect(find.text('Đang tự động đặt lại...'), findsOneWidget);
      repo.current = row(reset: 'COMPLETED');
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpAndSettle();
      expect(repo.getCalls, greaterThan(0));
      expect(repo.resetCalls, 1);
      expect(find.textContaining('Đã hủy'), findsOneWidget);
      expect(
        find.text('Pi đã xác nhận đặt lại. Lịch sử phiên được giữ nguyên.'),
        findsOneWidget,
      );
      expect(find.textContaining('Đã hoàn tất'), findsNothing);
      final calls = repo.getCalls;
      await tester.pump(const Duration(seconds: 3));
      expect(repo.getCalls, calls);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  test(
    'Uncertain POST is queried before automatic retry; confirmation and financial guard are preserved',
    () async {
      final repo = FakeAdminSessions()..resetError = const NetworkException();
      final state = AdminSessionProvider(repository: repo);
      await state.load();
      final body = {
        'reason': 'TEST ONLY retry',
        'confirm_session_code': 'SES-RESET',
      };
      await state.reset(state.items.single, body);
      expect(state.isUnconfirmed('session-reset'), isTrue);
      expect(state.items.single.resetComplete, isFalse);
      repo.resetError = null;
      await state.refreshPending();
      expect(repo.getCalls, 1);
      expect(repo.resetCalls, 2);
      expect(repo.confirmation, body);
      expect(state.items.single.pending, isTrue);
      repo.current = row(reset: 'COMPLETED');
      await state.refreshPending();
      expect(state.items.single.status, 'cancelled');
      expect(state.needsRefresh, isFalse);
      state.dispose();
    },
  );

  test(
    'Lost POST response never resubmits if server already has reset; permanent failure is not retried',
    () async {
      final repo = FakeAdminSessions()..resetError = const NetworkException();
      final state = AdminSessionProvider(repository: repo);
      await state.load();
      await state.reset(state.items.single, {
        'reason': 'TEST ONLY',
        'confirm_session_code': 'SES-RESET',
      });
      repo.current = row(reset: 'RESET_PENDING');
      await state.refreshPending();
      expect(repo.resetCalls, 1);
      expect(state.items.single.pending, isTrue);
      expect(state.isUnconfirmed('session-reset'), isFalse);
      state.dispose();
      final forbidden = FakeAdminSessions()
        ..resetError = const ApiException(
          message: 'Không có quyền',
          statusCode: 403,
        );
      final denied = AdminSessionProvider(repository: forbidden);
      await denied.load();
      await denied.reset(denied.items.single, {
        'reason': 'TEST ONLY',
        'confirm_session_code': 'SES-RESET',
      });
      await denied.refreshPending();
      expect(denied.needsRefresh, isFalse);
      expect(forbidden.resetCalls, 1);
      denied.dispose();
    },
  );

  test(
    'Refresh does not lose pending sessions outside the first page',
    () async {
      final repo = FakeAdminSessions()..current = row(reset: 'RESET_PENDING');
      final state = AdminSessionProvider(repository: repo);
      await state.load();
      repo.pendingList = () async => const AdminSessionPage([], 100);
      await state.load(silent: true);
      expect(state.items.single.id, 'session-reset');
      expect(state.needsRefresh, isTrue);
      repo.current = row(reset: 'COMPLETED');
      await state.refreshPending();
      expect(state.items.single.status, 'cancelled');
      state.dispose();
    },
  );
}

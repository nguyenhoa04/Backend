import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'package:smart_vending_app/features/sessions/presentation/widgets/settlement_receipt.dart';

SessionLifecycleModel receipt({
  int charged = 50000,
  int remaining = 15000,
  String status = 'completed',
  String payment = 'partially_paid',
  int? currentBalance = 0,
}) => SessionLifecycleModel.fromJson({
  'session_id': 'receipt-session',
  'order_id': 'receipt-order',
  'status': status,
  'session_status': status == 'completed' ? 'completed' : 'pending_checkout',
  'payment_status': payment,
  'settlement_state': status == 'review_required'
      ? 'REVIEW_REQUIRED'
      : remaining == 0 && payment == 'paid'
      ? 'FULLY_PAID'
      : 'SETTLED_WITH_DEBT',
  'total': 65000,
  'final_amount': '65000',
  'charged': charged,
  'debt_original': 65000 - charged,
  'debt_remaining': remaining,
  'debt_id': 'receipt-debt',
  'wallet_balance_after': 0,
  'wallet_balance': currentBalance,
  'lifecycle_version': 1,
  'updated_at': '2026-10-20T00:00:00Z',
});

Future<void> showReceipt(
  WidgetTester tester,
  SessionLifecycleModel value, {
  bool dark = false,
}) async {
  tester.view.physicalSize = const Size(320, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: Colors.green,
          brightness: dark ? Brightness.dark : Brightness.light,
        ),
      ),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(
          context,
        ).copyWith(textScaler: const TextScaler.linear(1.5)),
        child: child!,
      ),
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: SettlementReceipt(lifecycle: value),
        ),
      ),
    ),
  );
}

void main() {
  for (final dark in [false, true]) {
    testWidgets(
      'Confirmed partial receipt uses exact Vietnamese amounts, 320px/1.5x dark=$dark',
      (tester) async {
        await showReceipt(tester, receipt(), dark: dark);
        expect(find.text('Đơn hàng đã được ghi nhận'), findsOneWidget);
        expect(find.text('Đã thanh toán: 50.000 đ'), findsOneWidget);
        expect(find.text('Công nợ còn lại: 15.000 đ'), findsOneWidget);
        expect(find.text('Số dư ví: 0 đ'), findsOneWidget);
        expect(find.textContaining('THANH TOÁN MỘT PHẦN'), findsOneWidget);
        expect(find.text('Thanh toán thành công'), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  }
  testWidgets(
    'Zero-wallet settlement is completed with unpaid debt and no imaginary debit',
    (tester) async {
      await showReceipt(
        tester,
        receipt(charged: 0, remaining: 65000, payment: 'unpaid'),
      );
      expect(find.text('Đơn hàng đã được ghi nhận'), findsOneWidget);
      expect(find.text('Đã thanh toán: 0 đ'), findsOneWidget);
      expect(find.text('Công nợ còn lại: 65.000 đ'), findsOneWidget);
      expect(find.textContaining('CHƯA THANH TOÁN'), findsOneWidget);
    },
  );
  testWidgets(
    'Repayment uses confirmed cumulative payment and current balance, preserving original capture',
    (tester) async {
      final value = receipt(
        remaining: 0,
        payment: 'paid',
        currentBalance: 35000,
      );
      await showReceipt(tester, value);
      expect(find.text('Đã thanh toán: 65.000 đ'), findsOneWidget);
      expect(find.text('Công nợ còn lại: 0 đ'), findsOneWidget);
      expect(find.text('Số dư ví: 35.000 đ'), findsOneWidget);
      expect(value.charged, 50000);
      expect(value.walletBalanceAfter, 0);
    },
  );
  for (final status in ['review_required', 'pending_checkout']) {
    testWidgets('$status never renders a successful partial settlement', (
      tester,
    ) async {
      await showReceipt(tester, receipt(status: status));
      expect(find.text('Đơn hàng đã được ghi nhận'), findsNothing);
      expect(find.text('Đã thanh toán: 50.000 đ'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
  testWidgets(
    'Inconsistent paid-with-debt metadata cannot claim successful settlement',
    (tester) async {
      await showReceipt(tester, receipt(payment: 'paid'));
      expect(find.text('Đơn hàng đã được ghi nhận'), findsNothing);
      expect(find.text('Đã thanh toán: 50.000 đ'), findsNothing);
    },
  );
}

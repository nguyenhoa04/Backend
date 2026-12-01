import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/sessions/data/models/session_lifecycle_model.dart';
import 'partial_payment_receipt_test.dart' show showReceipt;

SessionLifecycleModel value({
  String state = 'completed',
  String payment = 'paid',
}) => SessionLifecycleModel.fromJson({
  'session_id': 'payos-session',
  'order_id': 'payos-order',
  'status': state,
  'session_status': state,
  'payment_status': payment,
  'payment_method': 'payos',
  'external_paid': 12000,
  'total': 12000,
  'charged': 0,
  'debt_original': 0,
  'debt_remaining': 0,
  'settlement_state': state == 'review_required'
      ? 'REVIEW_REQUIRED'
      : 'FULLY_PAID',
  'final_amount': '12000',
  'updated_at': '2026-12-01T00:00:00Z',
});

void main() {
  testWidgets(
    'PayOS receipt identifies external money without claiming wallet debit',
    (tester) async {
      final paid = value();
      expect(paid.isCompleted, isTrue);
      expect(paid.isDebtBacked, isFalse);
      await showReceipt(tester, paid);
      expect(find.text('Đã thanh toán qua PayOS: 12.000 đ'), findsOneWidget);
      expect(find.textContaining('Đã trừ ví'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
  for (final state in ['pending_checkout', 'review_required']) {
    testWidgets('$state cannot render external-payment success', (
      tester,
    ) async {
      final pending = value(state: state, payment: 'unpaid');
      expect(pending.isCompleted, isFalse);
      await showReceipt(tester, pending);
      expect(find.textContaining('Đã thanh toán qua PayOS'), findsNothing);
    });
  }
}

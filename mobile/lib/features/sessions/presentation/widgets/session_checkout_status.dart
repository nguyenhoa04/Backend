import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/theme/app_theme.dart';
import '../../data/models/session_lifecycle_model.dart';
import 'settlement_receipt.dart';

/// Presents backend progress without initiating or inferring payment.
class SessionCheckoutStatus extends StatelessWidget {
  final SessionLifecycleModel lifecycle;

  const SessionCheckoutStatus({super.key, required this.lifecycle});

  @override
  Widget build(BuildContext context) {
    final status = lifecycle.status;
    final failed = status == 'payment_failed';
    final review = status == 'review_required';
    final message = switch (status) {
      'finalizing' || 'processing' => 'Processing checkout...',
      'awaiting_events' => 'Synchronizing your cart...',
      'review_required' => 'Purchase requires verification',
      'stuck_open' => 'The door has been open too long. Please close it.',
      'door_open_warning' => 'Please close the door when you finish shopping.',
      'payment_processing' => 'Processing payment...',
      'payment_failed' => 'Payment failed',
      'pending_checkout' => 'Cart finalized — payment required',
      'completed' =>
        lifecycle.isCompleted
            ? lifecycle.paymentStatus == 'paid'
                  ? 'Payment successful'
                  : lifecycle.isDebtBacked
                  ? 'Mua hàng đã hoàn tất • Còn công nợ'
                  : 'Session completed'
            : 'Payment confirmation pending',
      _ => 'Waiting for checkout confirmation',
    };
    final guidance = review
        ? 'Your cart needs to be checked before payment can proceed.'
        : lifecycle.isDebtBacked
        ? 'Nạp tiền để trả số nợ còn lại. Không thanh toán lại toàn bộ đơn hàng.'
        : failed
        ? 'Top up your wallet if needed, then review your order to retry payment.'
        : 'Checkout updates will appear automatically.';
    final color = failed
        ? AppTheme.statusFailed
        : lifecycle.isCompleted
        ? AppTheme.primary
        : AppTheme.statusPendingCheckout;

    return Container(
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: color.withValues(alpha: 0.3), width: 1.5),
      ),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            message,
            style: Theme.of(context).textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.w700,
              color: failed ? color : AppTheme.textPrimary,
            ),
          ),
          const SizedBox(height: 8),
          Text(guidance),
          if (lifecycle.total != null) SettlementReceipt(lifecycle: lifecycle),
          if (lifecycle.failureReason != null) ...[
            const SizedBox(height: 8),
            Text(lifecycle.failureReason!),
          ],
          if ((failed || status == 'pending_checkout') &&
              lifecycle.orderId != null)
            TextButton(
              onPressed: () => context.push('/orders/${lifecycle.orderId}'),
              child: Text(
                lifecycle.isDebtBacked
                    ? 'Xem đơn hàng và công nợ'
                    : 'Review Order / Retry Payment',
              ),
            ),
          if (failed ||
              status == 'pending_checkout' ||
              (lifecycle.debtRemaining ?? 0) > 0)
            TextButton(
              onPressed: () => context.push('/topup'),
              child: const Text('Top Up Wallet'),
            ),
        ],
      ),
    );
  }
}

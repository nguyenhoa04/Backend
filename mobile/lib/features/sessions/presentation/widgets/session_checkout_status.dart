import 'package:smart_vending_app/core/localization/app_vi.dart';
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
      'reset_pending' => 'Phiên đang chờ quản trị viên đặt lại',
      'cancelled' => 'Phiên mua sắm đã được hủy',
      'finalizing' || 'processing' => 'Đang xử lý đơn hàng...',
      'awaiting_events' => 'Đang đồng bộ giỏ hàng...',
      'review_required' => 'Giao dịch cần được xác minh',
      'stuck_open' => 'Cửa đã mở quá lâu. Vui lòng đóng cửa tủ.',
      'door_open_warning' => 'Vui lòng đóng cửa tủ khi mua sắm xong.',
      'payment_processing' => 'Đang xử lý thanh toán...',
      'payment_failed' => 'Thanh toán thất bại',
      'pending_checkout' => 'Giỏ hàng đã chốt — cần thanh toán',
      'completed' =>
        lifecycle.isCompleted
            ? lifecycle.paymentStatus == 'paid'
                  ? 'Thanh toán thành công'
                  : lifecycle.isDebtBacked
                  ? 'Mua hàng đã hoàn tất • Còn công nợ'
                  : 'Phiên mua sắm đã hoàn tất'
            : 'Đang chờ xác nhận thanh toán',
      _ => 'Đang chờ xác nhận đơn hàng',
    };
    final guidance = status == 'reset_pending'
        ? 'Đang chờ Pi xác nhận cửa đóng, khóa an toàn và kết thúc phiên cũ. Chưa thể mở phiên mới.'
        : review
        ? 'Cần kiểm tra giỏ hàng trước khi thanh toán.'
        : lifecycle.isDebtBacked
        ? 'Nạp tiền để trả số nợ còn lại. Không thanh toán lại toàn bộ đơn hàng.'
        : failed
        ? 'Hãy nạp tiền nếu cần rồi kiểm tra đơn hàng để thử thanh toán lại.'
        : 'Thông tin thanh toán sẽ tự động cập nhật.';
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
            Text(
              AppVi.errorMessage(
                lifecycle.failureReason,
                code: lifecycle.failureCode,
              ),
            ),
          ],
          if ((failed || status == 'pending_checkout') &&
              lifecycle.orderId != null)
            TextButton(
              onPressed: () => context.push('/orders/${lifecycle.orderId}'),
              child: Text(
                lifecycle.isDebtBacked
                    ? 'Xem đơn hàng và công nợ'
                    : 'Xem đơn hàng / Thử thanh toán lại',
              ),
            ),
          if (failed ||
              status == 'pending_checkout' ||
              (lifecycle.debtRemaining ?? 0) > 0)
            TextButton(
              onPressed: () => context.push('/topup'),
              child: const Text('Nạp tiền vào ví'),
            ),
        ],
      ),
    );
  }
}

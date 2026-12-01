import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:url_launcher/url_launcher.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'package:smart_vending_app/features/wallet/data/models/payos_topup_model.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';

/// Bank QR -> verified backend funding receipt -> refresh existing wallet state.
class TopUpScreen extends ConsumerStatefulWidget {
  const TopUpScreen({super.key});
  @override
  ConsumerState<TopUpScreen> createState() => _TopUpScreenState();
}

class _TopUpScreenState extends ConsumerState<TopUpScreen>
    with WidgetsBindingObserver {
  final _amount = TextEditingController();
  final _note = TextEditingController();
  Timer? _timer;
  String? _refreshedId;
  String? _refreshError;
  bool _financialBusy = false;
  String? _financialOwner;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      final id = ref.read(authProvider).user?.id;
      if (id != null) await ref.read(payosTopupProvider).restore(id);
      if (!mounted) return;
      _timer = Timer.periodic(const Duration(seconds: 3), (_) {
        if (!mounted ||
            WidgetsBinding.instance.lifecycleState ==
                AppLifecycleState.paused) {
          return;
        }
        final current = ref.read(payosTopupProvider).current;
        if (current != null &&
            ((!current.credited && !current.closed) || _refreshError != null)) {
          _refresh();
        }
      });
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _refresh();
  }

  void _refresh() {
    final payment = ref.read(payosTopupProvider).current;
    if (payment != null && payment.credited) {
      unawaited(_financialRefresh(payment, force: true));
      return;
    }
    final id = ref.read(authProvider).user?.id;
    if (id != null) unawaited(ref.read(payosTopupProvider).refresh(id));
  }

  Future<void> _create() async {
    final amount = int.tryParse(_amount.text.trim());
    if (amount == null || amount < 2000 || amount > 2147483647) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Nhập số tiền từ 2.000 đến 2.147.483.647 đồng.'),
        ),
      );
      return;
    }
    final owner = ref.read(authProvider).user?.id;
    if (owner == null) return;
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Xác nhận nạp tiền'),
        content: Text(
          'Tạo mã thanh toán ${formatVnd(amount)}? Ví chỉ được cộng khi hệ thống xác nhận tiền đã chuyển. Tiền nạp sẽ ưu tiên trả công nợ còn tồn tại.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Tạo mã QR'),
          ),
        ],
      ),
    );
    if (accepted != true ||
        !mounted ||
        ref.read(authProvider).user?.id != owner) {
      return;
    }
    await ref
        .read(payosTopupProvider)
        .create(
          owner,
          amount,
          description: _note.text.trim().isEmpty ? null : _note.text.trim(),
        );
  }

  Future<void> _financialRefresh(
    PayosTopupModel payment, {
    bool force = false,
  }) async {
    if ((!force && _refreshedId == payment.id) || !payment.credited) return;
    final id = ref.read(authProvider).user?.id;
    if (id == null || id != payment.userId) return;
    if (_financialBusy && _financialOwner == id) return;
    _financialOwner = id;
    _financialBusy = true;
    _refreshedId = payment.id;
    try {
      await Future.wait([
        ref.read(walletProvider).loadWallet(id),
        ref.read(debtProvider).refresh(),
        ref.read(orderProvider).refreshOrders(userId: id),
        ref.read(sessionProvider).refresh(userId: id),
      ]);
      if (!mounted || ref.read(authProvider).user?.id != id) return;
      if (ref.read(walletProvider).error != null) {
        throw StateError('Balance refresh pending');
      }
      setState(() => _refreshError = null);
    } catch (_) {
      if (mounted && ref.read(authProvider).user?.id == id) {
        setState(
          () => _refreshError =
              'Tiền đã được ghi nhận. Số dư và lịch sử sẽ cập nhật khi kết nối lại.',
        );
      }
    } finally {
      if (_financialOwner == id) _financialBusy = false;
    }
  }

  Future<void> _open(PayosTopupModel payment) async {
    final uri = payment.safeCheckoutUri;
    if (uri == null) return;
    try {
      if (await launchUrl(uri, mode: LaunchMode.externalApplication)) return;
    } catch (_) {
      /* A copyable link remains available if no browser is installed. */
    }
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Chưa mở được trang thanh toán. Bạn có thể sao chép link để mở trong trình duyệt.',
          ),
        ),
      );
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    _amount.dispose();
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final funding = ref.watch(payosTopupProvider);
    final wallet = ref.watch(walletProvider).wallet;
    final payment = funding.current;
    ref.listen(payosTopupProvider.select((state) => state.current), (_, value) {
      if (value != null && value.credited) unawaited(_financialRefresh(value));
    });
    return Scaffold(
      appBar: AppBar(title: const Text('Nạp tiền vào ví')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (wallet != null && wallet.balanceVnd != null)
              Text(
                'Số dư hiện tại: ${formatVnd(wallet.balanceVnd!)}',
                style: Theme.of(context).textTheme.titleLarge,
              ),
            const SizedBox(height: 16),
            const DebtSummaryCard(),
            if (funding.error != null) ...[
              AppInlineMessage(message: funding.error!),
              TextButton(
                onPressed: funding.busy ? null : _refresh,
                child: const Text('Khôi phục yêu cầu đang chờ'),
              ),
            ],
            if (payment == null && funding.pending == null) ...[
              const Text('Chọn số tiền nạp qua PayOS'),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [50000, 100000, 200000, 500000]
                    .map(
                      (value) => ActionChip(
                        label: Text(formatVnd(value)),
                        onPressed: funding.busy
                            ? null
                            : () => setState(() => _amount.text = '$value'),
                      ),
                    )
                    .toList(),
              ),
              const SizedBox(height: 16),
              TextField(
                key: const ValueKey('payos-amount'),
                controller: _amount,
                enabled: !funding.busy,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: const InputDecoration(labelText: 'Số tiền (đ)'),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _note,
                enabled: !funding.busy,
                maxLength: 100,
                decoration: const InputDecoration(
                  labelText: 'Ghi chú (không bắt buộc)',
                ),
              ),
              FilledButton(
                onPressed: funding.busy ? null : _create,
                child: const Text('Nạp tiền'),
              ),
            ],
            if (payment == null && funding.pending != null)
              Text(
                'Có yêu cầu nạp ${formatVnd(funding.pending!.amount)} chưa được xác nhận. Khôi phục cùng yêu cầu để tránh nạp trùng.',
              ),
            if (funding.busy)
              const Padding(
                padding: EdgeInsets.all(16),
                child: Center(child: CircularProgressIndicator()),
              ),
            if (payment != null) ...[
              Text(
                'Số tiền nạp: ${formatVnd(payment.amount)}',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              if (payment.sandbox)
                const AppInlineMessage(
                  message: 'Đây là giao dịch mô phỏng, không chuyển tiền thật.',
                ),
              if (payment.credited) ...[
                const Text(
                  'Nạp tiền thành công',
                  key: ValueKey('payos-credited'),
                ),
                Text('Tiền đã nạp: ${formatVnd(payment.amount)}'),
                Text('Đã trả nợ: ${formatVnd(payment.debtApplied!)}'),
                Text(
                  'Số dư ví sau giao dịch: ${formatVnd(payment.walletBalanceAfter!)}',
                ),
                if (_refreshError != null) Text(_refreshError!),
                TextButton(
                  onPressed: _refresh,
                  child: const Text('Cập nhật số dư'),
                ),
                FilledButton(
                  onPressed: () => context.pop(),
                  child: const Text('Về ví'),
                ),
                TextButton(
                  onPressed: funding.newRequest,
                  child: const Text('Nạp thêm'),
                ),
              ] else if (payment.closed) ...[
                Text(
                  payment.status == 'CANCELLED'
                      ? 'Yêu cầu đã hủy. Ví chưa được cộng tiền.'
                      : 'Yêu cầu đã hết hạn. Ví chưa được cộng tiền.',
                ),
                TextButton(
                  onPressed: funding.newRequest,
                  child: const Text('Tạo yêu cầu mới'),
                ),
              ] else if (payment.needsReview) ...[
                const AppInlineMessage(
                  message:
                      'Giao dịch cần được kiểm tra. Chưa xác nhận cộng tiền vào ví; vui lòng kiểm tra lại hoặc liên hệ hỗ trợ.',
                ),
                OutlinedButton(
                  onPressed: funding.busy ? null : _refresh,
                  child: const Text('Kiểm tra trạng thái'),
                ),
              ] else ...[
                const Text(
                  'Đang chờ xác nhận thanh toán. Tạo mã QR hoặc mở trang thanh toán không làm tăng số dư ví.',
                ),
                if (payment.canPay) ...[
                  const SizedBox(height: 16),
                  if ((payment.qrCode ?? payment.safeCheckoutUri?.toString())
                      case final String qr)
                    Center(
                      child: Container(
                        color: Colors.white,
                        padding: const EdgeInsets.all(12),
                        child: QrImageView(
                          data: qr,
                          size: 220,
                          backgroundColor: Colors.white,
                        ),
                      ),
                    ),
                  Text(
                    payment.qrCode != null
                        ? 'Dùng ứng dụng ngân hàng quét mã và chuyển đúng số tiền.'
                        : 'Quét mã để mở trang thanh toán PayOS.',
                  ),
                  SelectableText(
                    'Nội dung chuyển khoản: ${payment.description}',
                  ),
                  if (payment.safeCheckoutUri != null) ...[
                    FilledButton(
                      onPressed: () => _open(payment),
                      child: const Text('Mở trang thanh toán PayOS'),
                    ),
                    TextButton(
                      onPressed: () async {
                        await Clipboard.setData(
                          ClipboardData(
                            text: payment.safeCheckoutUri.toString(),
                          ),
                        );
                      },
                      child: const Text('Sao chép link thanh toán'),
                    ),
                  ],
                ],
                OutlinedButton(
                  onPressed: funding.busy ? null : _refresh,
                  child: const Text('Tôi đã chuyển tiền – kiểm tra'),
                ),
                TextButton(
                  onPressed: funding.busy || (payment.paidAmount ?? 0) > 0
                      ? null
                      : () {
                          final user = ref.read(authProvider).user?.id;
                          if (user != null) unawaited(funding.cancel(user));
                        },
                  child: const Text('Hủy yêu cầu'),
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }
}

// Legacy research/demo view; production /topup uses verified payOS funding.
import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';

/// Top-up screen with preset chips, custom input, and confirmation.
class MockTopUpScreen extends ConsumerStatefulWidget {
  const MockTopUpScreen({super.key});

  @override
  ConsumerState<MockTopUpScreen> createState() => _MockTopUpScreenState();
}

class _MockTopUpScreenState extends ConsumerState<MockTopUpScreen> {
  final _amountCtrl = TextEditingController();
  final _descCtrl = TextEditingController();
  final _presets = <int>[50000, 100000, 200000, 500000];
  int? _selectedPreset;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final userId = ref.read(authProvider).user?.id;
      if (userId == null) return;
      final wallet = ref.read(walletProvider);
      await wallet.restorePendingTopup(userId);
      if (!mounted) return;
      if (wallet.pendingTopup case final pending?) {
        setState(() {
          _amountCtrl.text = pending.amount.toString();
          _descCtrl.text = pending.description ?? '';
        });
      }
      ref.read(debtProvider).refresh();
    });
  }

  @override
  void dispose() {
    _amountCtrl.dispose();
    _descCtrl.dispose();
    super.dispose();
  }

  // ── Helpers ──────────────────────────────────────────────────

  int? _currentAmount() {
    if (_selectedPreset != null) return _selectedPreset;
    final parsed = int.tryParse(_amountCtrl.text.replaceAll(',', ''));
    return (parsed != null && parsed > 0) ? parsed : null;
  }

  Future<void> _submit() async {
    final amount = _currentAmount();
    if (amount == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Vui lòng chọn hoặc nhập số tiền hợp lệ')),
      );
      return;
    }

    final userId = ref.read(authProvider).user?.id;
    if (userId == null) return;

    // Confirm
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) {
        final fmt = NumberFormat('#,##0', 'vi_VN');
        return AlertDialog(
          title: const Text('Xác nhận nạp tiền'),
          content: Text(
            'Nạp ${fmt.format(amount)} đ? Tiền nạp sẽ trả công nợ trước; phần còn lại vào ví khi tính năng công nợ được bật.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Hủy'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Xác nhận'),
            ),
          ],
        );
      },
    );
    if (confirmed != true || !mounted) return;

    final description = _descCtrl.text.trim().isEmpty
        ? null
        : _descCtrl.text.trim();

    final success = await ref
        .read(walletProvider)
        .topUp(userId, amount, description: description);

    if (!mounted) return;

    if (success) {
      final wp = ref.read(walletProvider);
      // Refresh current projections after the immutable top-up receipt is saved.
      await Future.wait([
        wp.loadWallet(userId, silent: true),
        ref.read(debtProvider).refresh(),
        ref.read(orderProvider).refreshOrders(userId: userId),
        ref.read(sessionProvider).refresh(userId: userId),
      ]);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Nạp tiền thành công'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Tiền đã nạp: ${formatVnd(amount)}'),
                Text(
                  wp.lastTopupDebtApplied == null
                      ? 'Đang cập nhật phân bổ trả nợ. Xem lịch sử công nợ để xác nhận.'
                      : 'Đã trả nợ: ${formatVnd(wp.lastTopupDebtApplied!)}',
                ),
                if (wp.lastTopupWalletBalance != null)
                  Text(
                    'Số dư ví sau giao dịch: ${formatVnd(wp.lastTopupWalletBalance!)}',
                  ),
                if (ref.read(debtProvider).error != null)
                  const Text(
                    'Giao dịch đã thành công. Thông tin công nợ sẽ được cập nhật khi kết nối lại.',
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Đóng'),
            ),
          ],
        ),
      );
      if (mounted) context.pop();
    }
    // Error is shown inline (watched rebuild).
  }

  // ── Build ────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final wp = ref.watch(walletProvider);
    final theme = Theme.of(context);
    final currencyFmt = NumberFormat('#,##0', 'vi_VN');

    return Scaffold(
      appBar: AppBar(title: const Text('Nạp tiền vào ví')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // ── Current balance ──────────────────────────────
            if (wp.wallet != null)
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Row(
                  children: [
                    Icon(
                      Icons.account_balance_wallet_outlined,
                      color: theme.colorScheme.primary,
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Số dư hiện tại',
                            style: theme.textTheme.bodySmall,
                          ),
                          Text(
                            '${currencyFmt.format(wp.wallet!.balance)} ${AppVi.currencySymbol(wp.wallet!.currency)}',
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 24),

            const DebtSummaryCard(),
            if (wp.pendingTopup != null) ...[
              Text(
                'Có yêu cầu nạp ${formatVnd(wp.pendingTopup!.amount)} chưa được xác nhận. Vui lòng thử lại cùng yêu cầu.',
              ),
              TextButton(
                onPressed: wp.isTopUpLoading
                    ? null
                    : () => setState(() {
                        _selectedPreset = null;
                        _amountCtrl.text = wp.pendingTopup!.amount.toString();
                        _descCtrl.text = wp.pendingTopup!.description ?? '';
                      }),
                child: const Text('Khôi phục yêu cầu đang chờ'),
              ),
            ],
            // ── Preset chips ────────────────────────────────
            Text(
              'Chọn nhanh',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: _presets.map((amt) {
                final isSelected = _selectedPreset == amt;
                return ChoiceChip(
                  label: Text('${currencyFmt.format(amt)} đ'),
                  selected: isSelected,
                  onSelected: wp.isTopUpLoading
                      ? null
                      : (selected) {
                          setState(() {
                            _selectedPreset = selected ? amt : null;
                            if (selected) _amountCtrl.clear();
                          });
                        },
                );
              }).toList(),
            ),
            const SizedBox(height: 20),

            // ── Custom amount ───────────────────────────────
            Text(
              'Hoặc nhập số tiền khác',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 10),
            TextFormField(
              controller: _amountCtrl,
              keyboardType: TextInputType.number,
              inputFormatters: [
                TextInputFormatter.withFunction(
                  (oldValue, newValue) =>
                      RegExp(r'^\d*$').hasMatch(newValue.text)
                      ? newValue
                      : oldValue,
                ),
              ],
              enabled: !wp.isTopUpLoading,
              decoration: const InputDecoration(
                labelText: 'Số tiền (đ)',
                prefixIcon: Icon(Icons.monetization_on_outlined),
              ),
              onChanged: (_) {
                if (_selectedPreset != null) {
                  setState(() => _selectedPreset = null);
                }
              },
            ),
            const SizedBox(height: 14),

            // ── Description (optional) ──────────────────────
            TextFormField(
              controller: _descCtrl,
              enabled: !wp.isTopUpLoading,
              decoration: const InputDecoration(
                labelText: 'Ghi chú (không bắt buộc)',
                prefixIcon: Icon(Icons.note_outlined),
              ),
              maxLength: 100,
            ),
            const SizedBox(height: 20),

            // ── Error ───────────────────────────────────────
            if (wp.topUpError != null) ...[
              AppInlineMessage(message: wp.topUpError!),
              const SizedBox(height: 12),
            ],

            // ── Submit ──────────────────────────────────────
            SizedBox(
              height: 48,
              child: ElevatedButton.icon(
                onPressed: wp.isTopUpLoading ? null : _submit,
                icon: wp.isTopUpLoading
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.white,
                        ),
                      )
                    : const Icon(Icons.add_circle_outline),
                label: Text(wp.isTopUpLoading ? 'Đang xử lý…' : 'Nạp tiền'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/utils/formatters.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';

/// Top-up screen with preset chips, custom input, and confirmation.
class TopUpScreen extends ConsumerStatefulWidget {
  const TopUpScreen({super.key});

  @override
  ConsumerState<TopUpScreen> createState() => _TopUpScreenState();
}

class _TopUpScreenState extends ConsumerState<TopUpScreen> {
  final _amountCtrl = TextEditingController();
  final _descCtrl = TextEditingController();
  final _presets = <double>[50000, 100000, 200000, 500000];
  double? _selectedPreset;

  @override
  void dispose() {
    _amountCtrl.dispose();
    _descCtrl.dispose();
    super.dispose();
  }

  // ── Helpers ──────────────────────────────────────────────────

  double? _currentAmount() {
    if (_selectedPreset != null) return _selectedPreset;
    final parsed = double.tryParse(_amountCtrl.text.replaceAll(',', ''));
    return (parsed != null && parsed > 0) ? parsed : null;
  }

  Future<void> _submit() async {
    final amount = _currentAmount();
    if (amount == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please select or enter a valid amount')),
      );
      return;
    }

    final userId = ref.read(authProvider).user?.id;
    if (userId == null) return;

    // Confirm
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) {
        final fmt = AppFormatters.currency;
        return AlertDialog(
          title: const Text('Confirm Top-Up'),
          content: Text('Add ${fmt.format(amount)} VND to your wallet?'),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Confirm'),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;

    final description = _descCtrl.text.trim().isEmpty
        ? null
        : _descCtrl.text.trim();

    final success = await ref
        .read(walletProvider)
        .topUp(userId, amount, description: description);

    if (!mounted) return;

    if (success) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text('Top-up successful! ✅'),
          backgroundColor: Colors.green.shade600,
        ),
      );
      context.pop(); // Return to wallet screen.
    }
    // Error is shown inline (watched rebuild).
  }

  // ── Build ────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final wp = ref.watch(walletProvider);
    final theme = Theme.of(context);
    final currencyFmt = AppFormatters.currency;

    return Scaffold(
      appBar: AppBar(title: const Text('Top Up Wallet')),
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
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Current Balance',
                          style: theme.textTheme.bodySmall,
                        ),
                        Text(
                          '${currencyFmt.format(wp.wallet!.balance)} ${wp.wallet!.currency}',
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 24),

            // ── Preset chips ────────────────────────────────
            Text(
              'Quick Select',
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
                  label: Text('${currencyFmt.format(amt)} ₫'),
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
              'Or Enter Custom Amount',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 10),
            TextFormField(
              controller: _amountCtrl,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Amount (VND)',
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
              decoration: const InputDecoration(
                labelText: 'Note (optional)',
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
                label: Text(wp.isTopUpLoading ? 'Processing…' : 'Top Up'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

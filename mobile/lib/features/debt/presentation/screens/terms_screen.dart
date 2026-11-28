import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:smart_vending_app/app/providers.dart';
import '../widgets/terms_consent.dart';
import '../../../auth/presentation/widgets/registration_terms_panel.dart';
import '../../../auth/presentation/widgets/registration_purchase_consent.dart';

class TermsScreen extends ConsumerStatefulWidget {
  const TermsScreen({super.key});
  @override
  ConsumerState<TermsScreen> createState() => _TermsScreenState();
}

class _TermsScreenState extends ConsumerState<TermsScreen> {
  String? _consentedVersion;
  bool _submitting = false;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) ref.read(debtProvider).refresh();
      if (mounted) ref.read(registrationTermsProvider).load();
    });
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(debtProvider);
    final terms = state.terms;
    final account = ref.watch(registrationTermsProvider);
    if (terms?.mode == 'demo') {
      return Scaffold(
        appBar: AppBar(title: const Text('Thỏa thuận thử nghiệm')),
        body: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            if (state.accepted == true)
              const Text(
                'Đã ghi nhận xác nhận demo cho phiên bản hiện hành; không phải chấp thuận pháp lý.',
              ),
            RegistrationTermsPanel(controller: account, enabled: !_submitting),
            RegistrationPurchaseConsent(
              state: state,
              demo: account.isDemo ? account : null,
              checked: account.purchaseChecked,
              enabled: !_submitting,
              onChanged: (v) => account.choose('purchase', v),
            ),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: !account.isDemo || !account.ready || _submitting
                  ? null
                  : () async {
                      setState(() => _submitting = true);
                      await state.acknowledgeDemo(
                        account.demoAcknowledgements!,
                      );
                      if (mounted) setState(() => _submitting = false);
                    },
              child: const Text('Ghi nhận xác nhận demo'),
            ),
            if (state.error != null) Text(state.error!),
          ],
        ),
      );
    }
    return Scaffold(
      appBar: AppBar(title: const Text('Mua hàng & công nợ')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          const Text(
            'Bạn cần tự chọn chấp thuận phiên bản đã được phê duyệt trước khi mở tủ với tính năng công nợ. Bạn vẫn có thể sử dụng ví và trả nợ khi chưa chấp thuận.',
          ),
          const SizedBox(height: 16),
          if (terms != null)
            TermsConsent(
              terms: terms,
              contentText: state.content?.text,
              verified: state.contentVerified,
              checked: _consentedVersion == terms.identity,
              onChanged: _submitting
                  ? null
                  : (value) => setState(
                      () => _consentedVersion = value ? terms.identity : null,
                    ),
            ),
          if (state.accepted == true)
            const Text('Bạn đã chấp nhận phiên bản hiện hành.'),
          if (state.contentError != null) Text(state.contentError!),
          if (state.error != null) Text(state.error!),
          if (state.loading) const LinearProgressIndicator(),
          const SizedBox(height: 16),
          FilledButton(
            onPressed:
                !state.contentVerified ||
                    terms == null ||
                    _consentedVersion != terms.identity ||
                    _submitting
                ? null
                : () async {
                    setState(() => _submitting = true);
                    final success = await ref
                        .read(debtProvider)
                        .acceptCurrentTerms(expectedIdentity: terms.identity);
                    if (!mounted) return;
                    setState(() => _submitting = false);
                    if (success && context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('Đã ghi nhận chấp nhận điều khoản.'),
                        ),
                      );
                    }
                  },
            child: Text(_submitting ? 'Đang gửi...' : 'Chấp nhận điều khoản'),
          ),
          TextButton(
            onPressed: state.loading || _submitting ? null : state.refresh,
            child: const Text('Tải lại'),
          ),
        ],
      ),
    );
  }
}

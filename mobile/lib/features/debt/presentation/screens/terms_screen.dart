import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:smart_vending_app/app/providers.dart';
import '../widgets/terms_consent.dart';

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
    });
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(debtProvider);
    final terms = state.terms;
    return Scaffold(
      appBar: AppBar(title: const Text('Điều khoản mua hàng')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          const Text(
            'Chấp nhận điều khoản hiện hành trước khi mua hàng. Bạn vẫn có thể sử dụng ví và trả nợ.',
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
                        .acceptCurrentTerms();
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

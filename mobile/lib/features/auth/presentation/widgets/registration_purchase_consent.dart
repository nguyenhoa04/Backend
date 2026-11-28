import 'package:flutter/material.dart';
import '../../../debt/presentation/providers/debt_provider.dart';
import '../providers/registration_terms_controller.dart';
import 'registration_document_sheet.dart';
import 'registration_terms_panel.dart';

/// Purchase consent has its own version/hash and never becomes account consent.
class RegistrationPurchaseConsent extends StatelessWidget {
  final DebtProvider state;
  final bool checked;
  final bool enabled;
  final ValueChanged<bool> onChanged;
  final RegistrationTermsController? demo;
  const RegistrationPurchaseConsent({
    super.key,
    required this.state,
    required this.checked,
    required this.onChanged,
    this.enabled = true,
    this.demo,
  });

  @override
  Widget build(BuildContext context) {
    final demoController = demo;
    if (demoController?.isDemo == true) {
      const title = 'Thỏa thuận thử nghiệm — Ví ảo và công nợ mô phỏng';
      void openDemo() => showRegistrationDocument(
        context,
        purpose: 'purchase',
        controller: demoController!,
      );
      return Column(
        key: const ValueKey('registration-purchase-section'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: 16),
          Text(title, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 6),
          Text(
            'Phiên bản ${demoController!.documents['purchase']!.version} · DỰ THẢO — CHƯA CÓ HIỆU LỰC',
            style: Theme.of(context).textTheme.bodySmall,
          ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            key: const ValueKey('open-registration-purchase'),
            onPressed: enabled && demoController.canRead('purchase')
                ? openDemo
                : null,
            icon: const Icon(Icons.receipt_long_outlined),
            label: const Text('Thỏa thuận đầy đủ'),
          ),
          const SizedBox(height: 8),
          RegistrationConsentRow(
            key: const ValueKey('registration-consent-purchase'),
            purpose: 'purchase',
            required: true,
            prefix: 'Tôi xác nhận đã đọc ',
            linkLabel: title,
            suffix: '.',
            checked: checked,
            onChanged: enabled && demoController.canChoose('purchase')
                ? onChanged
                : null,
            onOpen: enabled && demoController.canRead('purchase')
                ? openDemo
                : null,
            helperText:
                'Chỉ áp dụng thử nghiệm: trừ ví ảo, ghi nhận phần thiếu mô phỏng và trả nợ mô phỏng khi nạp ví. Trước lần mở tủ tiếp theo: hết công nợ và ví tối thiểu 10.000đ. Không phát sinh nghĩa vụ trả tiền thật.',
          ),
        ],
      );
    }
    final terms = state.terms;
    final verified = terms?.isApproved == true && state.contentVerified;
    final colors = Theme.of(context).colorScheme;
    void open() {
      final content = state.content;
      if (!verified || content == null || terms == null) return;
      // This adapter does not change the verified buffer or authorize consent.
      final document = AccountLegalDocument({
        'version': terms.version,
        'document_sha256': content.calculatedHash,
        'content': content.text,
        'status': 'APPROVED',
      });
      showModalBottomSheet<void>(
        context: context,
        useRootNavigator: true,
        isScrollControlled: true,
        useSafeArea: true,
        constraints: const BoxConstraints(maxWidth: double.infinity),
        builder: (_) => RegistrationDocumentSheet(
          purpose: 'purchase',
          document: document,
          isDraft: false,
          approved: true,
          plainText: true,
        ),
      );
    }

    return Column(
      key: const ValueKey('registration-purchase-section'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: 16),
        Text(
          'Thỏa thuận mua hàng & công nợ',
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: 6),
        Text(
          verified
              ? 'Phiên bản ${terms!.version} — nội dung đã được xác minh.'
              : terms == null && state.error == null
              ? 'Đang tải và xác minh thỏa thuận…'
              : terms?.isApproved != true
              ? 'Chưa có thỏa thuận mua hàng & công nợ được phê duyệt.'
              : 'Chưa xác minh được nội dung thỏa thuận.',
          style: Theme.of(
            context,
          ).textTheme.bodySmall?.copyWith(color: colors.onSurfaceVariant),
        ),
        const SizedBox(height: 8),
        OutlinedButton.icon(
          key: const ValueKey('open-registration-purchase'),
          onPressed: enabled && verified ? open : null,
          icon: const Icon(Icons.receipt_long_outlined),
          label: const Text('Thỏa thuận đầy đủ'),
        ),
        const SizedBox(height: 8),
        RegistrationConsentRow(
          key: const ValueKey('registration-consent-purchase'),
          purpose: 'purchase',
          required: true,
          prefix: 'Tôi đồng ý với ',
          linkLabel: 'Thỏa thuận mua hàng & công nợ',
          suffix: '.',
          checked: checked,
          onChanged: enabled && verified ? onChanged : null,
          onOpen: enabled && verified ? open : null,
          helperText:
              'Bắt buộc trước khi mua hàng có công nợ: thanh toán từ ví, ghi nhận phần thiếu và tự động trả nợ khi nạp ví. Lựa chọn này riêng với điều khoản tài khoản và dữ liệu.'
              '${!verified && terms?.requiredForPurchase == false ? ' Khi công nợ chưa được bật, bạn vẫn có thể đăng ký tài khoản; ô này chỉ khả dụng sau phê duyệt và xác minh tài liệu.' : ''}',
        ),
        if (state.contentError != null || state.error != null) ...[
          const SizedBox(height: 6),
          Text(
            state.contentError ?? state.error!,
            style: Theme.of(
              context,
            ).textTheme.bodySmall?.copyWith(color: colors.error),
          ),
          TextButton(
            onPressed: enabled ? state.loadTerms : null,
            child: const Text('Tải lại thỏa thuận'),
          ),
        ],
      ],
    );
  }
}

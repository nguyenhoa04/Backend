import 'package:flutter/material.dart';
import '../../data/models/debt_models.dart';

class TermsConsent extends StatelessWidget {
  final PurchaseTerms terms;
  final bool checked;
  final String? contentText;
  final bool verified;
  final ValueChanged<bool>? onChanged;
  const TermsConsent({
    super.key,
    required this.terms,
    required this.checked,
    this.contentText,
    this.verified = false,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(
        'Điều khoản & Điều kiện — phiên bản ${terms.version}',
        style: Theme.of(context).textTheme.titleSmall,
      ),
      if (terms.documentUrl != null) SelectableText(terms.documentUrl!),
      if (verified && contentText != null)
        ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 320),
          child: SingleChildScrollView(child: SelectableText(contentText!)),
        ),
      if (!terms.isApproved)
        const Text(
          'Tài liệu điều khoản chưa được phê duyệt. Vui lòng liên hệ đơn vị vận hành để đọc điều khoản.',
        ),
      if (terms.isApproved && !verified)
        const Text(
          'Đang chờ xác minh nội dung điều khoản. Bạn vẫn có thể sử dụng ví.',
        ),
      CheckboxListTile(
        contentPadding: EdgeInsets.zero,
        controlAffinity: ListTileControlAffinity.leading,
        value: checked,
        onChanged:
            onChanged == null ||
                !verified ||
                contentText == null ||
                !terms.isApproved
            ? null
            : (value) => onChanged!(value ?? false),
        title: const Text('Tôi đã đọc và đồng ý với Điều khoản & Điều kiện.'),
      ),
    ],
  );
}

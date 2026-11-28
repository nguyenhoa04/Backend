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
        'Thỏa thuận mua hàng & công nợ — phiên bản ${terms.version}',
        style: Theme.of(context).textTheme.titleSmall,
      ),
      const SizedBox(height: 8),
      const Text(
        'Đọc cơ chế thanh toán từ ví, ghi nhận phần thiếu, tự động trả nợ khi nạp ví và điều kiện mở tủ trong bản đầy đủ bên dưới. '
        'Thỏa thuận này riêng với Điều khoản tài khoản, Chính sách dữ liệu và lựa chọn nghiên cứu AI.',
      ),
      const SizedBox(height: 8),
      if (terms.documentUrl != null) SelectableText(terms.documentUrl!),
      if (verified && contentText != null)
        ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 320),
          child: SingleChildScrollView(child: SelectableText(contentText!)),
        ),
      if (!terms.isApproved)
        const Text(
          'Chưa có thỏa thuận mua hàng & công nợ được phê duyệt. Không thể chấp thuận bản dự thảo để sử dụng thanh toán kèm công nợ.',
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
        title: const Text(
          'Tôi đã đọc và đồng ý với Thỏa thuận mua hàng & công nợ, bao gồm thanh toán từ ví, ghi nhận phần thiếu và tự động trả nợ khi nạp ví.',
        ),
      ),
    ],
  );
}

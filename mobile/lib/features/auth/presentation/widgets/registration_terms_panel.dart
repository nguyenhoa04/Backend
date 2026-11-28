import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';

import '../providers/registration_terms_controller.dart';
import 'registration_document_sheet.dart';
import 'registration_terms_presentation.dart';

class RegistrationTermsPanel extends StatelessWidget {
  final RegistrationTermsController controller;
  final bool enabled;
  const RegistrationTermsPanel({
    super.key,
    required this.controller,
    this.enabled = true,
  });

  @override
  Widget build(BuildContext context) {
    final c = controller;
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final uiColors = RegistrationUiColors(theme);
    final effectivenessNotice = c.isDemo
        ? 'Xác nhận chỉ dùng cho thử nghiệm học thuật; không phải chấp thuận pháp lý. Ví, nạp tiền, thanh toán và công nợ đều mô phỏng, không đại diện tiền thật hay nghĩa vụ tài chính có thể cưỡng chế.'
        : RegistrationTermsCopy.effectiveness(c.termsPublicationState);
    void open(String purpose) =>
        showRegistrationDocument(context, purpose: purpose, controller: c);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Card(
          key: const ValueKey('registration-summary-card'),
          margin: EdgeInsets.zero,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Điều khoản & quyền riêng tư',
                  style: theme.textTheme.titleLarge?.copyWith(
                    color: colors.onSurface,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  'Trước khi tạo tài khoản, vui lòng đọc các điểm chính và tài liệu bên dưới.',
                  style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                ),
                if (c.isDraft || c.isDemo) ...[
                  const SizedBox(height: 12),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: uiColors.draftBackground,
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          c.isDemo
                              ? 'THỬ NGHIỆM HỌC THUẬT — VÍ ẢO, CÔNG NỢ MÔ PHỎNG'
                              : 'DỰ THẢO — CHƯA CÓ HIỆU LỰC',
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: uiColors.draftForeground,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Text(
                          c.isDemo
                              ? 'DỰ THẢO — CHƯA CÓ HIỆU LỰC. Mở và đọc từng tài liệu, đóng trình xem rồi tự chọn xác nhận demo. Không ghi nhận consent pháp lý chính thức.'
                              : 'Chỉ xem trước giao diện; không ghi nhận chấp thuận pháp lý.',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: colors.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 8),
                const RegistrationSummaryRow(
                  icon: Icons.science_outlined,
                  title: 'Thử nghiệm & ví mô phỏng',
                  sentence:
                      'Ứng dụng đang thử nghiệm; ví sử dụng tiền mô phỏng, không quy đổi thành tiền thật.',
                ),
                const Divider(indent: 42),
                const RegistrationSummaryRow(
                  icon: Icons.lock_outline_rounded,
                  title: 'Dùng tủ an toàn',
                  sentence:
                      'Chỉ mở tủ khi được phép, không can thiệp thiết bị và đóng cửa sau khi lấy hàng.',
                ),
                const Divider(indent: 42),
                const RegistrationSummaryRow(
                  icon: Icons.receipt_long_outlined,
                  title: 'Công nợ',
                  sentence:
                      'Chỉ phát sinh khi tính năng được bật và người dùng chấp thuận điều khoản riêng.',
                ),
                const Divider(indent: 42),
                const RegistrationSummaryRow(
                  icon: Icons.camera_alt_outlined,
                  title: 'Dữ liệu camera/cảm biến',
                  sentence:
                      'Dữ liệu được xử lý để nhận diện sản phẩm, đối soát và bảo mật.',
                ),
                const Divider(indent: 42),
                const RegistrationSummaryRow(
                  icon: Icons.support_agent_outlined,
                  title: 'Khiếu nại & quyền của bạn',
                  sentence:
                      'Người dùng có thể khiếu nại giao dịch sai và thực hiện các quyền về dữ liệu cá nhân.',
                ),
                const SizedBox(height: 12),
                LayoutBuilder(
                  builder: (context, constraints) {
                    final style =
                        OutlinedButton.styleFrom(
                          minimumSize: const Size(0, 48),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 10,
                          ),
                          textStyle: theme.textTheme.labelLarge,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12),
                          ),
                          foregroundColor: colors.primary,
                          disabledForegroundColor: uiColors.disabledForeground,
                          disabledBackgroundColor: uiColors.disabledBackground,
                          elevation: 0,
                        ).copyWith(
                          side: WidgetStateProperty.resolveWith(
                            (states) => BorderSide(
                              color: states.contains(WidgetState.disabled)
                                  ? uiColors.disabledBorder
                                  : colors.primary.withValues(alpha: 0.55),
                            ),
                          ),
                        );
                    final buttons = [
                      OutlinedButton(
                        key: const ValueKey('open-registration-terms'),
                        style: style,
                        onPressed: enabled && c.canRead('terms')
                            ? () => open('terms')
                            : null,
                        child: const Text(
                          'Điều khoản đầy đủ',
                          textAlign: TextAlign.center,
                        ),
                      ),
                      OutlinedButton(
                        key: const ValueKey('open-registration-privacy'),
                        style: style,
                        onPressed: enabled && c.canRead('privacy')
                            ? () => open('privacy')
                            : null,
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            if (c.mode == 'loading') ...[
                              SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(
                                  key: const ValueKey(
                                    'registration-privacy-loading',
                                  ),
                                  strokeWidth: 2,
                                  color: colors.onSurfaceVariant,
                                  semanticsLabel: 'Đang tải Chính sách dữ liệu',
                                ),
                              ),
                              const SizedBox(width: 8),
                            ],
                            const Flexible(
                              child: Text(
                                'Chính sách dữ liệu',
                                textAlign: TextAlign.center,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ];
                    if (constraints.maxWidth < 300 ||
                        MediaQuery.textScalerOf(context).scale(1) > 1.3) {
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          buttons[0],
                          const SizedBox(height: 8),
                          buttons[1],
                        ],
                      );
                    }
                    return IntrinsicHeight(
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Expanded(child: buttons[0]),
                          const SizedBox(width: 8),
                          Expanded(child: buttons[1]),
                        ],
                      ),
                    );
                  },
                ),
                if (c.availabilityMessage != null) ...[
                  const SizedBox(height: 10),
                  Text(
                    c.availabilityMessage!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: colors.onSurfaceVariant,
                    ),
                  ),
                ],
                if (c.mode == 'loading') ...[
                  const SizedBox(height: 12),
                  const LinearProgressIndicator(),
                  const SizedBox(height: 6),
                  const Text('Đang xác minh tài liệu…'),
                ] else if (c.error != null) ...[
                  const SizedBox(height: 10),
                  Text(
                    c.error!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: colors.error,
                    ),
                  ),
                ],
                if (effectivenessNotice != null) ...[
                  const SizedBox(height: 16),
                  Text(
                    effectivenessNotice,
                    key: const ValueKey('registration-legal-note'),
                    style: theme.textTheme.bodySmall?.copyWith(
                      fontSize: 11,
                      color: colors.onSurfaceVariant,
                      height: 1.4,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        RegistrationConsentRow(
          key: const ValueKey('registration-consent-terms'),
          purpose: 'terms',
          required: true,
          prefix: 'Tôi đồng ý với ',
          linkLabel: 'Điều khoản sử dụng',
          suffix: '.',
          checked: c.termsChecked,
          onChanged: enabled && c.canChoose('terms')
              ? (v) => c.choose('terms', v)
              : null,
          onOpen: enabled && c.canRead('terms') ? () => open('terms') : null,
        ),
        const SizedBox(height: 8),
        RegistrationConsentRow(
          key: const ValueKey('registration-consent-privacy'),
          purpose: 'privacy',
          required: true,
          prefix: 'Tôi đã đọc ',
          linkLabel: 'Chính sách bảo vệ dữ liệu cá nhân',
          suffix: '.',
          checked: c.privacyChecked,
          onChanged: enabled && c.canChoose('privacy')
              ? (v) => c.choose('privacy', v)
              : null,
          onOpen: enabled && c.canRead('privacy')
              ? () => open('privacy')
              : null,
          helperText:
              'Xác nhận đã đọc không thay thế sự đồng ý xử lý dữ liệu riêng.',
          statusWarning:
              c.mode != 'loading' && c.error == null && !c.canRead('privacy'),
          statusText: c.canRead('privacy')
              ? null
              : c.mode == 'loading'
              ? 'Đang tải và xác minh chính sách dữ liệu…'
              : c.error != null
              ? 'Chưa xác minh được chính sách dữ liệu.'
              : c.documents['privacy'] == null
              ? 'Chính sách dữ liệu chưa khả dụng.'
              : 'Chính sách dữ liệu đang chờ phê duyệt.',
        ),
        const SizedBox(height: 8),
        RegistrationConsentRow(
          key: const ValueKey('registration-consent-research'),
          purpose: 'research',
          required: false,
          prefix: 'Tôi đồng ý tham gia ',
          linkLabel: 'nghiên cứu AI bổ sung',
          suffix: '.',
          checked: c.researchChecked,
          onChanged: enabled && c.canChoose('research')
              ? (v) => c.choose('research', v)
              : null,
          onOpen: c.isDemo && enabled
              ? () => open('privacy')
              : enabled &&
                    c.documents['research'] != null &&
                    c.canChoose('research')
              ? () => open('research')
              : null,
          helperText: c.isDemo
              ? 'Có thể từ chối hoặc rút lại; không chặn đăng ký. Chỉ lưu lựa chọn demo, không cho phép xử lý dữ liệu nghiên cứu thực tế.'
              : 'Có thể từ chối hoặc rút lại; không chặn đăng ký.',
        ),
        if (c.mode == 'error' && c.error != null)
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              onPressed: enabled && c.mode != 'loading' ? c.load : null,
              child: const Text('Tải lại tài liệu'),
            ),
          ),
      ],
    );
  }
}

class RegistrationSummaryRow extends StatelessWidget {
  final IconData icon;
  final String title;
  final String sentence;
  const RegistrationSummaryRow({
    super.key,
    required this.icon,
    required this.title,
    required this.sentence,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 9),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: theme.colorScheme.primary.withValues(alpha: 0.08),
              borderRadius: BorderRadius.circular(9),
            ),
            child: Icon(icon, size: 19, color: theme.colorScheme.primary),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: theme.colorScheme.onSurface,
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  sentence,
                  style: theme.textTheme.bodySmall?.copyWith(
                    height: 1.45,
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// All three decisions share the same decoration, spacing and checkbox layout.
/// A label link has its own recognizer, so opening a document never checks a box.
class RegistrationConsentRow extends StatefulWidget {
  final String purpose;
  final bool required;
  final String prefix;
  final String linkLabel;
  final String suffix;
  final bool checked;
  final ValueChanged<bool>? onChanged;
  final VoidCallback? onOpen;
  final String? helperText;
  final String? statusText;
  final bool statusWarning;
  const RegistrationConsentRow({
    super.key,
    required this.purpose,
    required this.required,
    required this.prefix,
    required this.linkLabel,
    required this.suffix,
    required this.checked,
    required this.onChanged,
    required this.onOpen,
    this.helperText,
    this.statusText,
    this.statusWarning = false,
  });

  @override
  State<RegistrationConsentRow> createState() => _RegistrationConsentRowState();
}

class _RegistrationConsentRowState extends State<RegistrationConsentRow> {
  final _link = TapGestureRecognizer();
  final _checkboxFocus = FocusNode();
  bool _rowFocused = false;

  @override
  void initState() {
    super.initState();
    _checkboxFocus.addListener(_focusChanged);
  }

  void _focusChanged() {
    if (mounted) setState(() {});
  }

  void _rowFocusChanged(bool focused) {
    if (mounted && _rowFocused != focused) {
      setState(() => _rowFocused = focused);
    }
  }

  @override
  void dispose() {
    _link.dispose();
    _checkboxFocus.removeListener(_focusChanged);
    _checkboxFocus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final uiColors = RegistrationUiColors(theme);
    final focused = _rowFocused || _checkboxFocus.hasFocus;
    final neutral = uiColors.neutralSurface;
    _link.onTap = widget.onOpen;
    return Material(
      color: focused || widget.checked
          ? Color.alphaBlend(
              colors.primary.withValues(alpha: focused ? 0.14 : 0.08),
              neutral,
            )
          : neutral,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(
          color: focused
              ? colors.primary
              : colors.outlineVariant.withValues(alpha: 0.6),
          width: focused ? 1.5 : 1,
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        focusColor: Colors.transparent,
        hoverColor: Colors.transparent,
        highlightColor: Colors.transparent,
        onFocusChange: _rowFocusChanged,
        canRequestFocus: widget.onChanged != null,
        onTap: widget.onChanged == null
            ? null
            : () => widget.onChanged!(!widget.checked),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: 48,
                height: 48,
                child: Checkbox(
                  key: ValueKey('registration-${widget.purpose}-checkbox'),
                  value: widget.checked,
                  onChanged: widget.onChanged == null
                      ? null
                      : (v) => widget.onChanged!(v ?? false),
                  focusNode: _checkboxFocus,
                  activeColor: colors.primary,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(5),
                  ),
                  materialTapTargetSize: MaterialTapTargetSize.padded,
                  focusColor: colors.primary.withValues(alpha: 0.16),
                  semanticLabel: widget.required
                      ? 'Bắt buộc: ${widget.prefix}${widget.linkLabel}'
                      : 'Tùy chọn: ${widget.prefix}${widget.linkLabel}',
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      key: ValueKey('registration-${widget.purpose}-chip'),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: widget.required
                            ? colors.primary.withValues(alpha: 0.10)
                            : colors.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(5),
                      ),
                      child: Text(
                        widget.required ? 'Bắt buộc' : 'Tùy chọn',
                        style: theme.textTheme.labelSmall?.copyWith(
                          fontSize: 10,
                          color: widget.required
                              ? colors.onPrimaryContainer
                              : colors.onSurfaceVariant,
                          letterSpacing: 0,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    const SizedBox(height: 5),
                    Text.rich(
                      key: ValueKey('registration-${widget.purpose}-label'),
                      TextSpan(
                        children: [
                          TextSpan(text: widget.prefix),
                          TextSpan(
                            text: widget.linkLabel,
                            recognizer: widget.onOpen == null ? null : _link,
                            mouseCursor: widget.onOpen == null
                                ? SystemMouseCursors.basic
                                : SystemMouseCursors.click,
                            style: TextStyle(
                              color: widget.onOpen == null
                                  ? colors.onSurfaceVariant
                                  : colors.primary,
                              decoration: widget.onOpen == null
                                  ? TextDecoration.none
                                  : TextDecoration.underline,
                              decorationColor: colors.primary,
                            ),
                          ),
                          TextSpan(text: widget.suffix),
                        ],
                      ),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        height: 1.4,
                        color: colors.onSurface,
                      ),
                    ),
                    if (widget.statusText != null) ...[
                      const SizedBox(height: 6),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Padding(
                            padding: const EdgeInsets.only(top: 1),
                            child: Icon(
                              Icons.info_outline_rounded,
                              key: ValueKey(
                                'registration-${widget.purpose}-status-icon',
                              ),
                              size: 15,
                              color: widget.statusWarning
                                  ? uiColors.pendingStatus
                                  : colors.onSurfaceVariant,
                            ),
                          ),
                          const SizedBox(width: 5),
                          Expanded(
                            child: Text(
                              widget.statusText!,
                              key: ValueKey(
                                'registration-${widget.purpose}-status',
                              ),
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: widget.statusWarning
                                    ? uiColors.pendingStatus
                                    : colors.onSurfaceVariant,
                                height: 1.4,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                    if (widget.helperText != null) ...[
                      const SizedBox(height: 6),
                      Text(
                        widget.helperText!,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: colors.onSurfaceVariant,
                          height: 1.4,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

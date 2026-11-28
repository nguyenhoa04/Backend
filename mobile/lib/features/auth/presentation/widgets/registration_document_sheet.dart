import 'package:flutter/material.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';

import '../providers/registration_terms_controller.dart';
import 'registration_terms_presentation.dart';

/// Render the exact verified Markdown string; never strip or rewrite its bytes.
Future<void> showRegistrationDocument(
  BuildContext context, {
  required String purpose,
  required RegistrationTermsController controller,
}) async {
  final hash = controller.documents[purpose]?.hash;
  await showModalBottomSheet<void>(
    context: context,
    useRootNavigator: true,
    isScrollControlled: true,
    useSafeArea: true,
    constraints: const BoxConstraints(maxWidth: double.infinity),
    backgroundColor: Theme.of(context).colorScheme.surface,
    builder: (context) => RegistrationDocumentSheet(
      purpose: purpose,
      document: controller.documents[purpose],
      isDraft: controller.isDraft,
      isDemo: controller.isDemo,
      approved: controller.isDocumentApproved(purpose),
      plainText: purpose == 'purchase',
    ),
  );
  if (hash != null) controller.markRead(purpose, hash);
}

class RegistrationDocumentSheet extends StatefulWidget {
  final String purpose;
  final AccountLegalDocument? document;
  final bool isDraft;
  final bool approved;
  final bool plainText;
  final bool isDemo;

  const RegistrationDocumentSheet({
    super.key,
    required this.purpose,
    required this.document,
    required this.isDraft,
    required this.approved,
    this.plainText = false,
    this.isDemo = false,
  });

  @override
  State<RegistrationDocumentSheet> createState() =>
      _RegistrationDocumentSheetState();
}

class _RegistrationDocumentSheetState extends State<RegistrationDocumentSheet> {
  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  String get _title => switch (widget.purpose) {
    'terms' => 'Điều khoản sử dụng',
    'privacy' => 'Chính sách bảo vệ dữ liệu cá nhân',
    'purchase' =>
      widget.isDemo
          ? 'Thỏa thuận thử nghiệm — Ví ảo và công nợ mô phỏng'
          : 'Thỏa thuận mua hàng & công nợ',
    _ => 'Nghiên cứu AI bổ sung',
  };

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final uiColors = RegistrationUiColors(theme);
    final document = widget.document;
    return SizedBox(
      key: const ValueKey('registration-document-sheet'),
      height: MediaQuery.sizeOf(context).height,
      child: SafeArea(
        top: false,
        child: Column(
          children: [
            // This header stays outside the document's scroll view.
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 8, 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(_title, style: theme.textTheme.titleLarge),
                        const SizedBox(height: 4),
                        Text(
                          document == null
                              ? 'Chưa có phiên bản được cung cấp'
                              : 'Phiên bản ${document.version}',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: colors.onSurfaceVariant,
                          ),
                        ),
                        if (widget.isDraft || widget.isDemo) ...[
                          const SizedBox(height: 8),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 6,
                            ),
                            decoration: BoxDecoration(
                              color: uiColors.draftBackground,
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Text(
                              widget.isDemo
                                  ? 'THỬ NGHIỆM HỌC THUẬT · DỰ THẢO — CHƯA CÓ HIỆU LỰC'
                                  : 'DỰ THẢO — CHƯA CÓ HIỆU LỰC',
                              style: theme.textTheme.labelSmall?.copyWith(
                                color: uiColors.draftForeground,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ] else if (document != null && !widget.approved) ...[
                          const SizedBox(height: 8),
                          Text(
                            'Tài liệu chưa được phê duyệt',
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: colors.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  IconButton(
                    key: const ValueKey('close-registration-document'),
                    tooltip: 'Đóng',
                    onPressed: () => Navigator.of(context).pop(),
                    icon: const Icon(Icons.close_rounded),
                  ),
                ],
              ),
            ),
            const Divider(height: 1),
            Expanded(
              child: document == null
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 460),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.description_outlined,
                                size: 40,
                                color: colors.onSurfaceVariant,
                              ),
                              const SizedBox(height: 12),
                              Text(
                                widget.purpose == 'privacy'
                                    ? 'Chính sách dữ liệu chưa khả dụng'
                                    : 'Tài liệu chưa khả dụng',
                                textAlign: TextAlign.center,
                                style: theme.textTheme.titleMedium,
                              ),
                              const SizedBox(height: 8),
                              Text(
                                'Chưa có nội dung được cung cấp hoặc xác minh. Bạn chưa thể xác nhận tài liệu này.',
                                textAlign: TextAlign.center,
                                style: theme.textTheme.bodyMedium,
                              ),
                            ],
                          ),
                        ),
                      ),
                    )
                  : widget.plainText
                  ? SingleChildScrollView(
                      controller: _scroll,
                      padding: const EdgeInsets.all(20),
                      child: SelectableText(
                        document.text,
                        key: const ValueKey('verified-purchase-text'),
                        style: theme.textTheme.bodyLarge?.copyWith(height: 1.6),
                      ),
                    )
                  : Align(
                      alignment: Alignment.topCenter,
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 760),
                        child: Scrollbar(
                          controller: _scroll,
                          child: Markdown(
                            key: const ValueKey(
                              'verified-registration-markdown',
                            ),
                            controller: _scroll,
                            data: document.text,
                            selectable: true,
                            padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
                            styleSheet: MarkdownStyleSheet.fromTheme(theme)
                                .copyWith(
                                  p: theme.textTheme.bodyLarge?.copyWith(
                                    height: 1.6,
                                    color: colors.onSurface,
                                  ),
                                  h1: theme.textTheme.headlineSmall?.copyWith(
                                    height: 1.35,
                                  ),
                                  h2: theme.textTheme.titleLarge?.copyWith(
                                    height: 1.45,
                                  ),
                                  h3: theme.textTheme.titleMedium?.copyWith(
                                    height: 1.45,
                                  ),
                                  blockSpacing: 16,
                                  listBullet: theme.textTheme.bodyLarge
                                      ?.copyWith(color: colors.primary),
                                  blockquotePadding: const EdgeInsets.all(12),
                                  blockquoteDecoration: BoxDecoration(
                                    color: colors.primary.withValues(
                                      alpha: 0.06,
                                    ),
                                    border: Border(
                                      left: BorderSide(
                                        color: colors.primary,
                                        width: 3,
                                      ),
                                    ),
                                  ),
                                ),
                            // A document view does not fetch unverified external image assets.
                            imageBuilder: (uri, title, alt) => Text(
                              alt ?? 'Hình ảnh',
                              style: theme.textTheme.bodyMedium,
                            ),
                          ),
                        ),
                      ),
                    ),
            ),
          ],
        ),
      ),
    );
  }
}

import 'package:flutter/material.dart';

import '../providers/registration_terms_controller.dart';

/// Vietnamese presentation copy selected from verified server state.
/// The existing API supplies publication metadata, not localized display text.
class RegistrationTermsCopy {
  RegistrationTermsCopy._();

  static String? effectiveness(TermsPublicationState? state) => switch (state) {
    TermsPublicationState.approved => 'Bản đầy đủ là văn bản có hiệu lực.',
    TermsPublicationState.draft =>
      'Bản đầy đủ chỉ có hiệu lực sau khi được phê duyệt và công bố.',
    TermsPublicationState.awaitingApproval =>
      'Văn bản đang chờ phê duyệt; chưa có hiệu lực.',
    TermsPublicationState.superseded =>
      'Phiên bản này đã được thay thế; không phải văn bản hiện hành.',
    null => null,
  };

  static String? disabledCta(
    RegistrationBlockReason? reason,
  ) => switch (reason) {
    RegistrationBlockReason.loadingDocuments =>
      'Đang tải và xác minh tài liệu bắt buộc. Vui lòng chờ.',
    RegistrationBlockReason.verificationFailed =>
      'Chưa xác minh được tài liệu bắt buộc. Vui lòng tải lại tài liệu.',
    RegistrationBlockReason.privacyUnavailable =>
      'Chưa thể tạo tài khoản vì Chính sách dữ liệu chưa khả dụng hoặc chưa được phê duyệt.',
    RegistrationBlockReason.termsUnavailable =>
      'Điều khoản sử dụng chưa sẵn sàng hoặc chưa được phê duyệt.',
    RegistrationBlockReason.requiredChoices =>
      'Vui lòng đánh dấu cả hai ô bắt buộc để tạo tài khoản.',
    RegistrationBlockReason.serverUnavailable =>
      'Chưa thể tạo tài khoản vì máy chủ chưa cung cấp tài liệu đăng ký bắt buộc.',
    null => null,
  };
}

/// Shared neutral disabled controls and consent surfaces in light/dark themes.
class RegistrationUiColors {
  final bool dark;
  RegistrationUiColors(ThemeData theme)
    : dark = theme.brightness == Brightness.dark;

  Color get neutralSurface =>
      dark ? const Color(0xFF25272B) : const Color(0xFFF4F5F7);
  Color get disabledBackground =>
      dark ? const Color(0xFF303238) : const Color(0xFFE8EAED);
  Color get disabledForeground =>
      dark ? const Color(0xFFAEB2BA) : const Color(0xFF737780);
  Color get disabledBorder =>
      dark ? const Color(0xFF62666F) : const Color(0xFFB9BDC5);
  Color get draftBackground =>
      dark ? Colors.blueGrey.shade900 : Colors.blueGrey.shade50;
  Color get draftForeground =>
      dark ? Colors.blueGrey.shade100 : Colors.blueGrey.shade800;
  Color get pendingStatus =>
      dark ? const Color(0xFFFFD180) : const Color(0xFF8A5800);
}

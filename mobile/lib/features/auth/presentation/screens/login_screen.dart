import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/app/theme/sv_theme.dart';
import 'package:smart_vending_app/shared/widgets/sv_logo.dart';
import '../widgets/registration_terms_panel.dart';
import '../widgets/registration_terms_presentation.dart';
import '../widgets/registration_purchase_consent.dart';

/// Combined login + register screen with a toggle.
class LoginScreen extends ConsumerStatefulWidget {
  final bool initialRegisterMode;
  final String? initialInviteCode;
  final String? initialRegistrationToken;
  final String? initialCabinetRef;
  final String? initialCabinetName;
  final String? initialValidationMessage;
  final bool isRegistrationQrValidated;
  final String? postAuthRedirect;
  final String? postAuthCabinetCode;

  const LoginScreen({
    super.key,
    this.initialRegisterMode = false,
    this.initialInviteCode,
    this.initialRegistrationToken,
    this.initialCabinetRef,
    this.initialCabinetName,
    this.initialValidationMessage,
    this.isRegistrationQrValidated = false,
    this.postAuthRedirect,
    this.postAuthCabinetCode,
  });

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _nameCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController();
  final _backendUrlCtrl = TextEditingController();

  bool? _darkMode;
  bool _termsChecked = false;
  String? _checkedTermsVersion;
  bool _obscure = true;
  bool _isRegisterMode = false;
  bool _showBackendEditor = false;

  bool get _hasRegistrationContext =>
      (widget.initialInviteCode?.isNotEmpty ?? false) ||
      (widget.initialRegistrationToken?.isNotEmpty ?? false) ||
      (widget.initialCabinetRef?.isNotEmpty ?? false) ||
      (widget.initialCabinetName?.isNotEmpty ?? false) ||
      widget.isRegistrationQrValidated;

  @override
  void initState() {
    super.initState();
    _isRegisterMode = widget.initialRegisterMode;
    if (_isRegisterMode) {
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => _loadRegistrationDocuments(),
      );
    }
  }

  void _loadRegistrationDocuments() {
    if (!mounted) return;
    ref.read(registrationTermsProvider).load();
    ref.read(debtProvider).loadTerms();
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _nameCtrl.dispose();
    _phoneCtrl.dispose();
    _backendUrlCtrl.dispose();
    super.dispose();
  }

  // ── Form submit ──────────────────────────────────────────────

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;

    // Clear any lingering error from a previous attempt.
    ref.read(authProvider).clearError();

    final auth = ref.read(authProvider);
    bool success;

    if (_isRegisterMode) {
      final account = ref.read(registrationTermsProvider);
      if (!account.ready) return;
      final consent = ref.read(debtProvider);
      final terms = consent.terms;
      if (!account.isDemo &&
          (terms == null || (terms.requiredForPurchase && !terms.isApproved))) {
        return;
      }
      if (account.isDraft && (terms!.requiredForPurchase || terms.isApproved)) {
        return;
      }
      if (!account.isDemo &&
          terms!.isApproved &&
          (!consent.contentVerified ||
              !_termsChecked ||
              _checkedTermsVersion != terms.identity)) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Vui lòng đọc và đồng ý với Thỏa thuận mua hàng & công nợ hiện hành.',
            ),
          ),
        );
        return;
      }
      success = await auth.register(
        email: _emailCtrl.text.trim(),
        fullName: _nameCtrl.text.trim(),
        password: _passwordCtrl.text,
        termsVersion: !account.isDemo && terms!.isApproved
            ? terms.version
            : null,
        displayedContentHash: !account.isDemo && terms!.isApproved
            ? consent.content?.calculatedHash
            : null,
        accountConsents: account.evidence,
        demoAcknowledgements: account.demoAcknowledgements,
        phoneNumber: _phoneCtrl.text.trim().isEmpty
            ? null
            : _phoneCtrl.text.trim(),
      );
    } else {
      success = await auth.login(
        email: _emailCtrl.text.trim(),
        password: _passwordCtrl.text,
      );
    }

    if (success && mounted) {
      await _completePostAuthFlow();
    }
    // If not successful, the provider's `error` will be shown by the
    // watched rebuild.
  }

  // ── Helpers ──────────────────────────────────────────────────

  String? _validateEmail(String? v) {
    if (v == null || v.trim().isEmpty) return 'Vui lòng nhập email';
    // Basic format check only; Backend EmailStr remains authoritative.
    if (!RegExp(r'^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$').hasMatch(v.trim())) {
      return 'Vui lòng nhập email hợp lệ, ví dụ ten@tenmien.com';
    }
    return null;
  }

  String? _validatePassword(String? v) {
    if (v == null || v.isEmpty) return 'Vui lòng nhập mật khẩu';
    if (v.runes.length < 8) return 'Mật khẩu cần ít nhất 8 ký tự';
    if (v.runes.length > 128) return 'Mật khẩu không được quá 128 ký tự';
    return null;
  }

  String? _validateName(String? v) {
    if (!_isRegisterMode) return null;
    if (v == null || v.trim().isEmpty) return 'Vui lòng nhập họ và tên';
    if (v.trim().runes.length < 2) return 'Họ và tên cần ít nhất 2 ký tự';
    if (v.trim().runes.length > 255) {
      return 'Họ và tên không được quá 255 ký tự';
    }
    return null;
  }

  String? _validatePhone(String? v) {
    if (v != null && v.trim().runes.length > 20) {
      return 'Số điện thoại không được quá 20 ký tự';
    }
    return null;
  }

  void _toggleMode() {
    setState(() {
      _isRegisterMode = !_isRegisterMode;
      _termsChecked = false;
      if (_isRegisterMode) _loadRegistrationDocuments();
      ref.read(authProvider).clearError();
    });
  }

  Future<void> _completePostAuthFlow() async {
    final user = ref.read(authProvider).user;
    final cabinetCode = widget.postAuthCabinetCode;

    if (widget.postAuthRedirect == 'cabinet-unlock' &&
        cabinetCode != null &&
        cabinetCode.isNotEmpty) {
      try {
        await ref.read(sessionProvider).requestUnlock(cabinetCode);
      } on AppException catch (error) {
        if (!mounted) return;
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(error.message)));
      }
    }

    if (!mounted) return;
    context.go(user?.isAdmin == true ? '/admin/dashboard' : '/home');
  }

  Future<void> _saveBackendUrl() async {
    final backendConfig = ref.read(backendConfigProvider);
    final success = await backendConfig.saveBaseUrl(_backendUrlCtrl.text);
    if (!mounted) return;

    if (success) {
      setState(() {
        _showBackendEditor = false;
        _termsChecked = false;
        _checkedTermsVersion = null;
      });
      if (_isRegisterMode) _loadRegistrationDocuments();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Đã đổi máy chủ thành ${backendConfig.baseUrl}'),
        ),
      );
    }
  }

  // ── Build ────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final dark = _darkMode ?? Theme.of(context).brightness == Brightness.dark;
    return Theme(
      data: dark ? SvTheme.dark() : SvTheme.light(),
      child: Builder(builder: _buildThemed),
    );
  }

  Widget _buildThemed(BuildContext context) {
    final auth = ref.watch(authProvider);
    final consent = ref.watch(debtProvider);
    final account = ref.watch(registrationTermsProvider);
    final purchaseTerms = consent.terms;
    final purchaseReady = account.isDemo
        ? account.canChoose('purchase') && account.purchaseChecked
        : purchaseTerms != null &&
              !(account.isDraft &&
                  (purchaseTerms.requiredForPurchase ||
                      purchaseTerms.isApproved)) &&
              (purchaseTerms.isApproved
                  ? consent.contentVerified &&
                        _termsChecked &&
                        _checkedTermsVersion == purchaseTerms.identity
                  : !purchaseTerms.requiredForPurchase);
    final registrationConsentReady =
        !_isRegisterMode || (account.ready && purchaseReady);
    final disabledHint = !account.ready
        ? RegistrationTermsCopy.disabledCta(account.registrationBlockReason)
        : !purchaseReady
        ? account.isDraft
              ? 'Đăng ký đang ở chế độ dự thảo; chưa thể ghi nhận chấp thuận mua hàng và công nợ.'
              : purchaseTerms?.isApproved == true && consent.contentVerified
              ? 'Vui lòng đọc và chọn riêng thỏa thuận mua hàng & công nợ.'
              : 'Chưa xác minh được thỏa thuận mua hàng & công nợ bắt buộc.'
        : null;
    final backendConfig = ref.watch(backendConfigProvider);
    final theme = Theme.of(context);

    if (!_showBackendEditor && _backendUrlCtrl.text != backendConfig.baseUrl) {
      _backendUrlCtrl.text = backendConfig.baseUrl;
    }

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Form(
                key: _formKey,
                child: AutofillGroup(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      // ── Logo ─────────────────────────────────
                      Align(
                        alignment: Alignment.centerRight,
                        child: IconButton(
                          tooltip:
                              Theme.of(context).brightness == Brightness.dark
                              ? 'Giao diện sáng'
                              : 'Giao diện tối',
                          icon: Icon(
                            Theme.of(context).brightness == Brightness.dark
                                ? Icons.light_mode_outlined
                                : Icons.dark_mode_outlined,
                          ),
                          onPressed: () => setState(
                            () => _darkMode =
                                Theme.of(context).brightness != Brightness.dark,
                          ),
                        ),
                      ),
                      const SvLogoImage(height: 72),
                      const SizedBox(height: 12),
                      Text(
                        'Smart Vending',
                        style: theme.textTheme.headlineMedium?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        _isRegisterMode
                            ? 'Tạo tài khoản'
                            : 'Đăng nhập để tiếp tục',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Flexible(
                            child: Text(
                              'Máy chủ: ${backendConfig.baseUrl}',
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: theme.colorScheme.onSurfaceVariant,
                              ),
                              textAlign: TextAlign.center,
                            ),
                          ),
                          TextButton(
                            onPressed: auth.isLoading
                                ? null
                                : () {
                                    setState(() {
                                      _showBackendEditor = !_showBackendEditor;
                                      _backendUrlCtrl.text =
                                          backendConfig.baseUrl;
                                    });
                                    backendConfig.clearError();
                                  },
                            child: Text(
                              _showBackendEditor ? 'Đóng' : 'Chỉnh sửa',
                            ),
                          ),
                        ],
                      ),
                      if (_showBackendEditor) ...[
                        TextFormField(
                          controller: _backendUrlCtrl,
                          keyboardType: TextInputType.url,
                          textInputAction: TextInputAction.done,
                          decoration: const InputDecoration(
                            labelText: 'Địa chỉ máy chủ',
                            hintText: 'http://192.168.0.102:8000',
                            prefixIcon: Icon(Icons.settings_ethernet_outlined),
                          ),
                          onFieldSubmitted: (_) => _saveBackendUrl(),
                        ),
                        const SizedBox(height: 10),
                        if (backendConfig.error != null) ...[
                          AppInlineMessage(
                            message: backendConfig.error!,
                            tone: AppInlineMessageTone.error,
                          ),
                          const SizedBox(height: 10),
                        ],
                        Row(
                          children: [
                            Expanded(
                              child: OutlinedButton(
                                onPressed: backendConfig.isSaving
                                    ? null
                                    : () async {
                                        final backendController = ref.read(
                                          backendConfigProvider,
                                        );
                                        final scaffoldMessenger =
                                            ScaffoldMessenger.of(context);
                                        await backendController
                                            .resetToDefault();
                                        if (!mounted) return;
                                        _backendUrlCtrl.text =
                                            backendController.baseUrl;
                                        scaffoldMessenger.showSnackBar(
                                          const SnackBar(
                                            content: Text(
                                              'Đã khôi phục địa chỉ máy chủ mặc định',
                                            ),
                                          ),
                                        );
                                      },
                                child: const Text('Mặc định'),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: ElevatedButton(
                                onPressed: backendConfig.isSaving
                                    ? null
                                    : _saveBackendUrl,
                                child: backendConfig.isSaving
                                    ? const SizedBox(
                                        height: 20,
                                        width: 20,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                          color: Colors.white,
                                        ),
                                      )
                                    : const Text('Lưu địa chỉ'),
                              ),
                            ),
                          ],
                        ),
                      ],
                      const SizedBox(height: 28),

                      if (_hasRegistrationContext) ...[
                        AppInlineMessage(
                          message: [
                            widget.isRegistrationQrValidated
                                ? 'Mã QR đăng ký đã được máy chủ xác minh.'
                                : 'Đã nhận mã QR đăng ký.',
                            if (widget.initialValidationMessage?.isNotEmpty ??
                                false)
                              AppVi.errorMessage(
                                widget.initialValidationMessage,
                                fallback: 'Thông tin mã QR đã được kiểm tra.',
                              ),
                            if (widget.initialInviteCode?.isNotEmpty ?? false)
                              'Mã mời: ${widget.initialInviteCode}.',
                            if (widget.initialRegistrationToken?.isNotEmpty ??
                                false)
                              'Mã đăng ký: ${widget.initialRegistrationToken}.',
                            if (widget.initialCabinetRef?.isNotEmpty ?? false)
                              'Tủ: ${widget.initialCabinetRef}.',
                            if (widget.initialCabinetName?.isNotEmpty ?? false)
                              'Tên tủ: ${widget.initialCabinetName}.',
                            if (widget.initialCabinetRef?.isNotEmpty ?? false)
                              'Bạn sẽ tiếp tục mở tủ sau khi đăng ký.',
                          ].join(' '),
                          tone: AppInlineMessageTone.info,
                        ),
                        const SizedBox(height: 16),
                      ],

                      // ── Full name (register only) ────────────
                      if (_isRegisterMode) ...[
                        TextFormField(
                          controller: _nameCtrl,
                          textInputAction: TextInputAction.next,
                          autofillHints: const [AutofillHints.name],
                          decoration: const InputDecoration(
                            labelText: 'Họ và tên',
                            prefixIcon: Icon(Icons.person_outline),
                          ),
                          validator: _validateName,
                        ),
                        const SizedBox(height: 14),
                      ],

                      // ── Email ────────────────────────────────
                      TextFormField(
                        controller: _emailCtrl,
                        keyboardType: TextInputType.emailAddress,
                        textInputAction: TextInputAction.next,
                        autofillHints: const [AutofillHints.email],
                        decoration: const InputDecoration(
                          labelText: 'Email',
                          prefixIcon: Icon(Icons.email_outlined),
                        ),
                        validator: _validateEmail,
                      ),
                      const SizedBox(height: 14),

                      // ── Phone (register only, optional) ─────
                      if (_isRegisterMode) ...[
                        TextFormField(
                          controller: _phoneCtrl,
                          keyboardType: TextInputType.phone,
                          textInputAction: TextInputAction.next,
                          autofillHints: const [AutofillHints.telephoneNumber],
                          decoration: const InputDecoration(
                            labelText: 'Số điện thoại (không bắt buộc)',
                            prefixIcon: Icon(Icons.phone_outlined),
                          ),
                          validator: _validatePhone,
                        ),
                        const SizedBox(height: 14),
                      ],

                      // ── Password ─────────────────────────────
                      TextFormField(
                        controller: _passwordCtrl,
                        obscureText: _obscure,
                        textInputAction: TextInputAction.done,
                        autofillHints: _isRegisterMode
                            ? const [AutofillHints.newPassword]
                            : const [AutofillHints.password],
                        decoration: InputDecoration(
                          labelText: 'Mật khẩu',
                          prefixIcon: const Icon(Icons.lock_outline),
                          suffixIcon: IconButton(
                            icon: Icon(
                              _obscure
                                  ? Icons.visibility_off_outlined
                                  : Icons.visibility_outlined,
                            ),
                            onPressed: () =>
                                setState(() => _obscure = !_obscure),
                          ),
                        ),
                        validator: _validatePassword,
                        onFieldSubmitted: (_) => _submit(),
                      ),

                      if (_isRegisterMode) ...[
                        const SizedBox(height: 16),
                        RegistrationTermsPanel(
                          controller: account,
                          enabled: !auth.isLoading,
                        ),
                        RegistrationPurchaseConsent(
                          state: consent,
                          demo: account.isDemo ? account : null,
                          checked: account.isDemo
                              ? account.purchaseChecked
                              : _termsChecked &&
                                    _checkedTermsVersion ==
                                        consent.terms?.identity,
                          enabled: !auth.isLoading && !account.isDraft,
                          onChanged: (value) => setState(() {
                            if (account.isDemo) {
                              account.choose('purchase', value);
                              return;
                            }
                            _termsChecked = value;
                            _checkedTermsVersion = consent.terms?.identity;
                          }),
                        ),
                      ],
                      // ── Error banner ─────────────────────────
                      if (auth.error != null) ...[
                        const SizedBox(height: 12),
                        AppInlineMessage(message: auth.error!),
                      ],
                      const SizedBox(height: 20),

                      // ── Submit button ────────────────────────
                      SizedBox(
                        width: double.infinity,
                        height: 48,
                        child: ElevatedButton(
                          onPressed: auth.isLoading || !registrationConsentReady
                              ? null
                              : _submit,
                          child: auth.isLoading
                              ? const SizedBox(
                                  height: 20,
                                  width: 20,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                    color: Colors.white,
                                  ),
                                )
                              : Text(
                                  _isRegisterMode
                                      ? 'Tạo tài khoản'
                                      : 'Đăng nhập',
                                ),
                        ),
                      ),
                      if (_isRegisterMode &&
                          !registrationConsentReady &&
                          disabledHint != null) ...[
                        const SizedBox(height: 8),
                        Text(
                          disabledHint,
                          key: const ValueKey('registration-disabled-hint'),
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                      const SizedBox(height: 16),

                      // ── Toggle login / register ─────────────
                      Wrap(
                        alignment: WrapAlignment.center,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            _isRegisterMode
                                ? 'Đã có tài khoản?'
                                : 'Chưa có tài khoản?',
                            style: theme.textTheme.bodySmall,
                          ),
                          TextButton(
                            onPressed: auth.isLoading ? null : _toggleMode,
                            child: Text(
                              _isRegisterMode ? 'Đăng nhập' : 'Đăng ký',
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      OutlinedButton.icon(
                        onPressed: auth.isLoading
                            ? null
                            : () => context.push('/qr-scan'),
                        icon: const Icon(Icons.qr_code_scanner),
                        label: const Text('Quét mã QR đăng ký'),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

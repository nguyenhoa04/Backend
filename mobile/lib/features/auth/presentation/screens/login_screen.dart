import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/terms_consent.dart';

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
        (_) => ref.read(debtProvider).loadTerms(),
      );
    }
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
      final consent = ref.read(debtProvider);
      final terms = consent.terms;
      if (terms?.isApproved == true &&
          (!consent.contentVerified ||
              !_termsChecked ||
              _checkedTermsVersion != terms!.identity)) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Vui lòng đọc và đồng ý với Điều khoản & Điều kiện hiện tại.',
            ),
          ),
        );
        return;
      }
      success = await auth.register(
        email: _emailCtrl.text.trim(),
        fullName: _nameCtrl.text.trim(),
        password: _passwordCtrl.text,
        termsVersion: terms?.isApproved == true ? terms!.version : null,
        displayedContentHash: terms?.isApproved == true
            ? consent.content?.calculatedHash
            : null,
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
    if (v == null || v.trim().isEmpty) return 'Email is required';
    if (!v.contains('@')) return 'Enter a valid email';
    return null;
  }

  String? _validatePassword(String? v) {
    if (v == null || v.isEmpty) return 'Password is required';
    if (v.length < 8) return 'Minimum 8 characters';
    return null;
  }

  String? _validateName(String? v) {
    if (!_isRegisterMode) return null;
    if (v == null || v.trim().isEmpty) return 'Full name is required';
    return null;
  }

  void _toggleMode() {
    setState(() {
      _isRegisterMode = !_isRegisterMode;
      _termsChecked = false;
      if (_isRegisterMode) ref.read(debtProvider).loadTerms();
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
      setState(() => _showBackendEditor = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Backend updated to ${backendConfig.baseUrl}')),
      );
    }
  }

  // ── Build ────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final consent = ref.watch(debtProvider);
    final registrationConsentReady =
        !_isRegisterMode ||
        consent.terms?.isApproved != true ||
        (consent.contentVerified &&
            _termsChecked &&
            _checkedTermsVersion == consent.terms!.identity);
    final backendConfig = ref.watch(backendConfigProvider);
    final theme = Theme.of(context);

    if (!_showBackendEditor && _backendUrlCtrl.text != backendConfig.baseUrl) {
      _backendUrlCtrl.text = backendConfig.baseUrl;
    }

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 28),
            child: Form(
              key: _formKey,
              child: AutofillGroup(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    // ── Logo ─────────────────────────────────
                    Icon(
                      Icons.storefront_outlined,
                      size: 72,
                      color: theme.colorScheme.primary,
                    ),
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
                          ? 'Create your account'
                          : 'Sign in to continue',
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: Colors.grey.shade600,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Flexible(
                          child: Text(
                            'Backend: ${backendConfig.baseUrl}',
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: Colors.grey.shade500,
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
                          child: Text(_showBackendEditor ? 'Close' : 'Edit'),
                        ),
                      ],
                    ),
                    if (_showBackendEditor) ...[
                      TextFormField(
                        controller: _backendUrlCtrl,
                        keyboardType: TextInputType.url,
                        textInputAction: TextInputAction.done,
                        decoration: const InputDecoration(
                          labelText: 'Backend URL',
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
                                      await backendController.resetToDefault();
                                      if (!mounted) return;
                                      _backendUrlCtrl.text =
                                          backendController.baseUrl;
                                      scaffoldMessenger.showSnackBar(
                                        const SnackBar(
                                          content: Text(
                                            'Backend reset to default',
                                          ),
                                        ),
                                      );
                                    },
                              child: const Text('Use Default'),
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
                                  : const Text('Save URL'),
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
                              ? 'Registration QR validated by backend.'
                              : 'Registration QR detected.',
                          if (widget.initialValidationMessage?.isNotEmpty ??
                              false)
                            '${widget.initialValidationMessage}.',
                          if (widget.initialInviteCode?.isNotEmpty ?? false)
                            'Invite: ${widget.initialInviteCode}.',
                          if (widget.initialRegistrationToken?.isNotEmpty ??
                              false)
                            'Token: ${widget.initialRegistrationToken}.',
                          if (widget.initialCabinetRef?.isNotEmpty ?? false)
                            'Cabinet: ${widget.initialCabinetRef}.',
                          if (widget.initialCabinetName?.isNotEmpty ?? false)
                            'Cabinet name: ${widget.initialCabinetName}.',
                          if (widget.initialCabinetRef?.isNotEmpty ?? false)
                            'You will continue to cabinet access after registration.',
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
                          labelText: 'Full Name',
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
                          labelText: 'Phone (optional)',
                          prefixIcon: Icon(Icons.phone_outlined),
                        ),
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
                        labelText: 'Password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          icon: Icon(
                            _obscure
                                ? Icons.visibility_off_outlined
                                : Icons.visibility_outlined,
                          ),
                          onPressed: () => setState(() => _obscure = !_obscure),
                        ),
                      ),
                      validator: _validatePassword,
                      onFieldSubmitted: (_) => _submit(),
                    ),

                    if (_isRegisterMode) ...[
                      const SizedBox(height: 12),
                      Builder(
                        builder: (context) {
                          final debt = ref.watch(debtProvider);
                          final terms = debt.terms;
                          return Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (terms == null) ...[
                                Text(debt.error ?? 'Đang tải điều khoản...'),
                                TextButton(
                                  onPressed: debt.loadTerms,
                                  child: const Text('Tải lại điều khoản'),
                                ),
                              ] else ...[
                                if (debt.contentError != null)
                                  Text(debt.contentError!),
                                TextButton(
                                  onPressed: auth.isLoading
                                      ? null
                                      : debt.loadTerms,
                                  child: const Text('Tải lại điều khoản'),
                                ),
                                TermsConsent(
                                  terms: terms,
                                  contentText: debt.content?.text,
                                  verified: debt.contentVerified,
                                  checked:
                                      _termsChecked &&
                                      _checkedTermsVersion == terms.identity,
                                  onChanged: auth.isLoading
                                      ? null
                                      : (value) => setState(() {
                                          _termsChecked = value;
                                          _checkedTermsVersion = terms.identity;
                                        }),
                                ),
                              ],
                            ],
                          );
                        },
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
                                _isRegisterMode ? 'Create Account' : 'Sign In',
                              ),
                      ),
                    ),
                    const SizedBox(height: 16),

                    // ── Toggle login / register ─────────────
                    Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Text(
                          _isRegisterMode
                              ? 'Already have an account?'
                              : "Don't have an account?",
                          style: theme.textTheme.bodySmall,
                        ),
                        TextButton(
                          onPressed: auth.isLoading ? null : _toggleMode,
                          child: Text(_isRegisterMode ? 'Sign In' : 'Register'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: auth.isLoading
                          ? null
                          : () => context.push('/qr-scan'),
                      icon: const Icon(Icons.qr_code_scanner),
                      label: const Text('Scan Registration QR'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

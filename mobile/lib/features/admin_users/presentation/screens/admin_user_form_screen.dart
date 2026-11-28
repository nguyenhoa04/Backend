import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import 'package:smart_vending_app/shared/widgets/app_loading.dart';

class AdminUserFormScreen extends ConsumerStatefulWidget {
  const AdminUserFormScreen({super.key, this.userId});

  final String? userId;

  bool get isEditing => userId != null;

  @override
  ConsumerState<AdminUserFormScreen> createState() =>
      _AdminUserFormScreenState();
}

class _AdminUserFormScreenState extends ConsumerState<AdminUserFormScreen> {
  final _formKey = GlobalKey<FormState>();
  final _emailController = TextEditingController();
  final _nameController = TextEditingController();
  final _phoneController = TextEditingController();
  final _passwordController = TextEditingController();

  UserModel? _user;
  String _role = 'user';
  String _status = 'active';
  bool _passwordVisible = false;
  bool _ready = false;

  bool get _isSelf =>
      widget.isEditing && ref.read(authProvider).user?.id == widget.userId;

  @override
  void initState() {
    super.initState();
    Future.microtask(_initialize);
  }

  Future<void> _initialize() async {
    final provider = ref.read(adminUserProvider);
    provider.clearError();
    if (!widget.isEditing) {
      if (mounted) setState(() => _ready = true);
      return;
    }
    final user = await provider.getUser(widget.userId!);
    if (!mounted || user == null) return;
    _user = user;
    _emailController.text = user.email;
    _nameController.text = user.fullName;
    _phoneController.text = user.phoneNumber ?? '';
    setState(() {
      _role = user.role;
      _status = user.status;
      _ready = true;
    });
  }

  @override
  void dispose() {
    _emailController.dispose();
    _nameController.dispose();
    _phoneController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_formKey.currentState!.validate()) return;
    final provider = ref.read(adminUserProvider);
    provider.clearError();

    final payload = <String, dynamic>{
      'email': _emailController.text.trim(),
      'full_name': _nameController.text.trim(),
      'phone_number': _emptyToNull(_phoneController.text),
      'role': _role,
      'status': _status,
    };
    if (widget.isEditing) {
      if (_passwordController.text.isNotEmpty) {
        payload['new_password'] = _passwordController.text;
      }
    } else {
      payload['password'] = _passwordController.text;
    }

    final saved = widget.isEditing
        ? await provider.updateUser(widget.userId!, payload)
        : await provider.createUser(payload);
    if (!mounted || saved == null) return;

    if (saved.id == ref.read(authProvider).user?.id) {
      await ref.read(authProvider).refreshProfile();
      if (!mounted) return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          widget.isEditing
              ? 'Đã cập nhật ${saved.fullName}.'
              : 'Đã tạo tài khoản ${saved.fullName}.',
        ),
      ),
    );
    context.pop(true);
  }

  String? _emptyToNull(String value) {
    final cleaned = value.trim();
    return cleaned.isEmpty ? null : cleaned;
  }

  String? _required(String? value, String label) {
    if (value == null || value.trim().isEmpty) return 'Vui lòng nhập $label.';
    return null;
  }

  String? _validateEmail(String? value) {
    final requiredError = _required(value, 'Email');
    if (requiredError != null) return requiredError;
    final email = value!.trim();
    if (!email.contains('@') || email.startsWith('@') || email.endsWith('@')) {
      return 'Vui lòng nhập email hợp lệ.';
    }
    return null;
  }

  String? _validatePassword(String? value) {
    final password = value ?? '';
    if (!widget.isEditing && password.isEmpty) return 'Vui lòng nhập mật khẩu.';
    if (password.isNotEmpty && password.length < 8) {
      return 'Mật khẩu phải có ít nhất 8 ký tự.';
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final provider = ref.watch(adminUserProvider);

    if (auth.user?.isAdmin != true) {
      return Scaffold(
        appBar: AppBar(title: const Text('Quản lý người dùng')),
        body: const AppEmptyView(
          icon: Icons.admin_panel_settings_outlined,
          title: 'Chỉ dành cho quản trị viên',
          message: 'Khu vực này chỉ dành cho tài khoản quản trị.',
        ),
      );
    }

    if (!_ready) {
      if (widget.isEditing && !provider.isLoading && provider.error != null) {
        return Scaffold(
          appBar: AppBar(title: const Text('Sửa người dùng')),
          body: AppEmptyView(
            icon: Icons.person_off_outlined,
            title: 'Tài khoản không khả dụng',
            message: provider.error!,
          ),
        );
      }
      return const Scaffold(
        body: SafeArea(child: AppLoading(message: 'Đang tải tài khoản...')),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.isEditing ? 'Sửa người dùng' : 'Thêm người dùng'),
      ),
      body: SafeArea(
        child: Form(
          key: _formKey,
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Text(
                widget.isEditing
                    ? 'Cập nhật ${_user?.fullName ?? 'tài khoản'}'
                    : 'Tạo tài khoản khách hàng hoặc nhân viên',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Quản trị viên, nhân viên và khách hàng dùng chung hệ thống tài khoản. Quyền truy cập phụ thuộc vai trò và trạng thái tài khoản.',
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              if (_isSelf) ...[
                const SizedBox(height: 16),
                const AppInlineMessage(
                  message:
                      'Bạn có thể sửa thông tin và mật khẩu, nhưng không thể tự xóa quyền quản trị hoặc vô hiệu hóa tài khoản của mình.',
                  tone: AppInlineMessageTone.info,
                ),
              ],
              if (provider.error != null) ...[
                const SizedBox(height: 16),
                AppInlineMessage(message: provider.error!),
              ],
              const SizedBox(height: 24),
              TextFormField(
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                autocorrect: false,
                textCapitalization: TextCapitalization.none,
                autofillHints: const [AutofillHints.email],
                decoration: const InputDecoration(
                  labelText: 'Email',
                  border: OutlineInputBorder(),
                ),
                validator: _validateEmail,
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _nameController,
                textCapitalization: TextCapitalization.words,
                decoration: const InputDecoration(
                  labelText: 'Họ và tên',
                  border: OutlineInputBorder(),
                ),
                validator: (value) => _required(value, 'họ và tên'),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _phoneController,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(
                  labelText: 'Số điện thoại (không bắt buộc)',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _passwordController,
                obscureText: !_passwordVisible,
                enableSuggestions: false,
                autocorrect: false,
                autofillHints: widget.isEditing
                    ? null
                    : const [AutofillHints.newPassword],
                decoration: InputDecoration(
                  labelText: widget.isEditing
                      ? 'Mật khẩu mới (không bắt buộc)'
                      : 'Mật khẩu',
                  helperText: widget.isEditing
                      ? 'Để trống để giữ mật khẩu hiện tại.'
                      : 'Tối thiểu 8 ký tự.',
                  border: const OutlineInputBorder(),
                  suffixIcon: IconButton(
                    tooltip: _passwordVisible ? 'Ẩn mật khẩu' : 'Hiện mật khẩu',
                    onPressed: () =>
                        setState(() => _passwordVisible = !_passwordVisible),
                    icon: Icon(
                      _passwordVisible
                          ? Icons.visibility_off
                          : Icons.visibility,
                    ),
                  ),
                ),
                validator: _validatePassword,
              ),
              const SizedBox(height: 20),
              DropdownButtonFormField<String>(
                initialValue: _role,
                decoration: const InputDecoration(
                  labelText: 'Vai trò',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(value: 'user', child: Text('Khách hàng')),
                  DropdownMenuItem(
                    value: 'operator',
                    child: Text('Nhân viên vận hành'),
                  ),
                  DropdownMenuItem(
                    value: 'admin',
                    child: Text('Quản trị viên'),
                  ),
                ],
                onChanged: _isSelf
                    ? null
                    : (value) {
                        if (value != null) setState(() => _role = value);
                      },
              ),
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                initialValue: _status,
                decoration: const InputDecoration(
                  labelText: 'Trạng thái tài khoản',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(value: 'active', child: Text('Hoạt động')),
                  DropdownMenuItem(
                    value: 'inactive',
                    child: Text('Ngừng hoạt động'),
                  ),
                  DropdownMenuItem(value: 'blocked', child: Text('Bị khóa')),
                ],
                onChanged: _isSelf
                    ? null
                    : (value) {
                        if (value != null) setState(() => _status = value);
                      },
              ),
              const SizedBox(height: 12),
              Text(
                'Tài khoản ngừng hoạt động hoặc bị khóa không thể đăng nhập. Thay đổi vai trò, trạng thái hoặc mật khẩu sẽ thu hồi các phiên đăng nhập hiện có.',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: 28),
              SizedBox(
                height: 52,
                child: ElevatedButton.icon(
                  onPressed: provider.isSubmitting ? null : _submit,
                  icon: provider.isSubmitting
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: Colors.white,
                          ),
                        )
                      : const Icon(Icons.save_outlined),
                  label: Text(
                    provider.isSubmitting
                        ? 'Saving...'
                        : widget.isEditing
                        ? 'Lưu thay đổi'
                        : 'Tạo tài khoản',
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

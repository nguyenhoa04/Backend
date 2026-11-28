import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/localization/app_vi.dart';
import 'package:smart_vending_app/shared/widgets/app_empty_view.dart';
import 'package:smart_vending_app/shared/widgets/app_inline_message.dart';
import '../data/admin_session_repository.dart';

class AdminSessionsScreen extends ConsumerStatefulWidget {
  const AdminSessionsScreen({super.key});
  @override
  ConsumerState<AdminSessionsScreen> createState() =>
      _AdminSessionsScreenState();
}

class _AdminSessionsScreenState extends ConsumerState<AdminSessionsScreen> {
  Timer? _timer;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || ref.read(authProvider).user?.isAdmin != true) return;
      ref.read(adminSessionProvider).load();
      _timer = Timer.periodic(const Duration(seconds: 1), (_) {
        if (!mounted || ref.read(authProvider).user?.isAdmin != true) return;
        final state = ref.read(adminSessionProvider);
        if (state.needsRefresh && !state.submitting) {
          state.refreshPending();
        }
      });
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _confirm(AdminSession row, {bool hardDelete = false}) async {
    final confirmation = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => _ResetConfirmation(session: row, hardDelete: hardDelete),
    );
    if (confirmation == null || !mounted) return;
    if (hardDelete) {
      final approved = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Xác nhận lần hai: xóa cứng?'),
          content: const Text(
            'Chỉ xóa hàng phiên trong cơ sở dữ liệu demo cô lập. Bằng chứng kiểm toán và dấu chặn sự kiện cũ vẫn được giữ lại. Không thể hoàn tác thao tác này.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Xác nhận xóa cứng'),
            ),
          ],
        ),
      );
      if (approved != true || !mounted) return;
      await ref.read(adminSessionProvider).hardDelete(row, confirmation);
    } else {
      final result = await ref
          .read(adminSessionProvider)
          .reset(row, confirmation);
      if (mounted && result != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              result['state'] == 'COMPLETED'
                  ? 'Pi đã xác nhận hủy và đặt lại phiên.'
                  : 'Đã gửi yêu cầu. Đang chờ Pi xác nhận; chưa hoàn tất đặt lại.',
            ),
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final admin = ref.watch(authProvider).user?.isAdmin == true;
    final state = ref.watch(adminSessionProvider);
    return Scaffold(
      appBar: AppBar(
        title: const Text('Quản lý phiên mua sắm'),
        actions: [
          if (admin)
            IconButton(
              tooltip: 'Tải lại phiên',
              onPressed: state.loading ? null : () => state.load(),
              icon: const Icon(Icons.refresh),
            ),
        ],
      ),
      body: !admin
          ? const AppEmptyView(
              message: 'Chỉ quản trị viên được hủy và đặt lại phiên.',
            )
          : SafeArea(
              child: RefreshIndicator(
                onRefresh: () => state.load(),
                child: ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(16),
                  children: [
                    const Text(
                      'Chỉ thực hiện khi cửa đã đóng và khóa an toàn. Phiên có chứng từ tài chính cần được đối soát theo quy trình hiện có.',
                    ),
                    if (state.error != null)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        child: AppInlineMessage(message: state.error!),
                      ),
                    if (state.loading) const LinearProgressIndicator(),
                    if (!state.loading && state.items.isEmpty)
                      const Padding(
                        padding: EdgeInsets.all(24),
                        child: Text('Chưa có phiên mua sắm.'),
                      ),
                    for (final row in state.items)
                      Card(
                        child: ExpansionTile(
                          key: ValueKey(row.id),
                          title: Text(row.code),
                          subtitle: Text(
                            '${row.data['cabinet_code'] ?? row.data['cabinet_id']} · ${AppVi.status(row.status)}',
                          ),
                          childrenPadding: const EdgeInsets.all(16),
                          expandedCrossAxisAlignment:
                              CrossAxisAlignment.stretch,
                          children: [
                            SelectableText('Mã phiên: ${row.id}'),
                            SelectableText(
                              'Người dùng: ${row.data['user_id']}',
                            ),
                            if (row.data['checkout_state'] != null)
                              Text(
                                'Thanh toán: ${AppVi.status(row.data['checkout_state'] as String)}',
                              ),
                            if (row.data['created_at'] != null)
                              Text(
                                'Ngày tạo: ${AppVi.dateFormat('dd/MM/yyyy HH:mm').format(DateTime.parse(row.data['created_at'] as String).toLocal())}',
                              ),
                            if (row.data['hardware']
                                case final Map hardware) ...[
                              Text(
                                'Cửa: ${AppVi.status(hardware['door_state'] as String?)} · Khóa: ${AppVi.status(hardware['lock_state'] as String?)}',
                              ),
                              if (hardware['received_at'] != null)
                                Text(
                                  'Nhận trạng thái: ${AppVi.dateFormat('dd/MM/yyyy HH:mm:ss').format(DateTime.parse(hardware['received_at'] as String).toLocal())}',
                                ),
                            ],
                            if (row.financialRecords.isNotEmpty)
                              const Text(
                                'Không thể đặt lại: phiên có đơn hàng, công nợ, giao dịch ví hoặc biến động kho.',
                              ),
                            if (row.pending)
                              Text(
                                row.reset?['progress_message'] as String? ??
                                    'ĐANG CHỜ PI XÁC NHẬN — hệ thống tự động thử lại. Phiên cũ bị chặn; chưa thể mở phiên mới.',
                              ),
                            if (state.isUnconfirmed(row.id))
                              const Text(
                                'Chưa xác nhận máy chủ đã nhận yêu cầu. Hệ thống đang tự kiểm tra kết nối và gửi lại an toàn.',
                              ),
                            if (row.resetComplete)
                              const Text(
                                'Pi đã xác nhận đặt lại. Lịch sử phiên được giữ nguyên.',
                              ),
                            if (row.reset?['reason'] != null)
                              Text('Lý do đặt lại: ${row.reset!['reason']}'),
                            if (row.reset?['previous_status'] != null)
                              Text(
                                'Trạng thái trước đó: ${AppVi.status(row.reset!['previous_status'] as String)}',
                              ),
                            if (row.reset?['requested_by'] != null)
                              SelectableText(
                                'Quản trị viên yêu cầu: ${row.reset!['requested_by']}',
                              ),
                            if (row.reset?['acknowledged_at'] != null)
                              Text(
                                'Pi xác nhận lúc: ${AppVi.dateFormat('dd/MM/yyyy HH:mm:ss').format(DateTime.parse(row.reset!['acknowledged_at'] as String).toLocal())}',
                              ),
                            if (row.reset?['gateway_error'] != null)
                              Text(
                                AppVi.errorMessage(
                                  row.reset!['gateway_error'] as String,
                                  fallback:
                                      'Pi chưa thể hoàn tất. Kiểm tra kết nối, trạng thái cửa/khóa rồi thử lại.',
                                ),
                              ),
                            const SizedBox(height: 12),
                            FilledButton.icon(
                              onPressed:
                                  state.submitting ||
                                      row.financialRecords.isNotEmpty ||
                                      row.resetComplete ||
                                      row.pending ||
                                      state.isUnconfirmed(row.id)
                                  ? null
                                  : () => _confirm(row),
                              icon: const Icon(Icons.restart_alt),
                              label: Text(
                                row.pending || state.isUnconfirmed(row.id)
                                    ? 'Đang tự động đặt lại...'
                                    : 'Hủy và đặt lại phiên',
                              ),
                            ),
                            if (row.canHardDelete)
                              Padding(
                                padding: const EdgeInsets.only(top: 8),
                                child: OutlinedButton.icon(
                                  onPressed:
                                      state.submitting ||
                                          row.financialRecords.isNotEmpty
                                      ? null
                                      : () => _confirm(row, hardDelete: true),
                                  icon: const Icon(Icons.delete_forever),
                                  label: const Text('Xóa cứng phiên demo'),
                                ),
                              ),
                          ],
                        ),
                      ),
                    if (state.items.length < state.total)
                      TextButton(
                        onPressed: state.loading
                            ? null
                            : () => state.load(more: true),
                        child: const Text('Xem thêm phiên'),
                      ),
                  ],
                ),
              ),
            ),
    );
  }
}

class _ResetConfirmation extends StatefulWidget {
  const _ResetConfirmation({required this.session, required this.hardDelete});
  final AdminSession session;
  final bool hardDelete;
  @override
  State<_ResetConfirmation> createState() => _ResetConfirmationState();
}

class _ResetConfirmationState extends State<_ResetConfirmation> {
  final _reason = TextEditingController();
  final _code = TextEditingController();
  @override
  void dispose() {
    _reason.dispose();
    _code.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ready =
        _reason.text.trim().length >= 5 && _code.text == widget.session.code;
    return AlertDialog(
      scrollable: true,
      title: Text(
        widget.hardDelete ? 'Xóa phiên thử nghiệm' : 'Hủy và đặt lại phiên?',
      ),
      content: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text('Phiên: ${widget.session.code}'),
          const Text(
            'Không mở khóa tủ, không trừ ví hay xóa chứng từ tài chính. Chỉ hoàn tất sau khi Pi xác nhận cửa đóng, khóa an toàn và dọn đúng phiên.',
          ),
          const SizedBox(height: 12),
          TextField(
            key: const Key('reset-reason'),
            controller: _reason,
            maxLength: 500,
            maxLines: 3,
            decoration: const InputDecoration(
              labelText: 'Lý do (ít nhất 5 ký tự)',
            ),
            onChanged: (_) => setState(() {}),
          ),
          TextField(
            key: const Key('reset-session-code'),
            controller: _code,
            maxLength: 32,
            decoration: const InputDecoration(
              labelText: 'Nhập lại mã phiên để xác nhận',
            ),
            onChanged: (_) => setState(() {}),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Hủy'),
        ),
        FilledButton(
          onPressed: !ready
              ? null
              : () => Navigator.pop(context, {
                  'reason': _reason.text.trim(),
                  'confirm_session_code': _code.text,
                }),
          child: Text(
            widget.hardDelete ? 'Tiếp tục xóa cứng' : 'Gửi yêu cầu đặt lại',
          ),
        ),
      ],
    );
  }
}

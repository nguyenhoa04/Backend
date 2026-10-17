import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/core/errors/app_exception.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/unlock_error_card.dart';

class MockScanScreen extends ConsumerStatefulWidget {
  const MockScanScreen({super.key});

  @override
  ConsumerState<MockScanScreen> createState() => _MockScanScreenState();
}

class _MockScanScreenState extends ConsumerState<MockScanScreen> {
  final _cabinetIdController = TextEditingController(text: 'cabinet_001');
  bool _isOpening = false;

  @override
  void dispose() {
    _cabinetIdController.dispose();
    super.dispose();
  }

  Future<void> _openCabinet() async {
    final cabinetId = _cabinetIdController.text.trim();
    if (cabinetId.isEmpty || _isOpening) return;

    setState(() => _isOpening = true);
    try {
      final session = await ref.read(sessionProvider).openCabinet(cabinetId);
      if (!mounted) return;
      context.push('/session-active', extra: session);
    } on AppException catch (e) {
      if (!mounted) return;
      final message = switch (e.statusCode) {
        401 => 'Not authenticated',
        409 when e.errorCode == null => 'Cabinet is currently in use',
        _ => e.message,
      };
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(content: Text(message)));
    } finally {
      if (mounted) {
        setState(() => _isOpening = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Scaffold(
      appBar: AppBar(title: const Text('Mock Cabinet Scan')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            const UnlockErrorCard(),
            const SizedBox(height: 24),
            Icon(
              Icons.qr_code_scanner,
              size: 72,
              color: theme.colorScheme.primary,
            ),
            const SizedBox(height: 28),
            TextField(
              controller: _cabinetIdController,
              enabled: !_isOpening,
              decoration: const InputDecoration(
                labelText: 'Cabinet ID',
                border: OutlineInputBorder(),
              ),
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _openCabinet(),
            ),
            const SizedBox(height: 24),
            SizedBox(
              width: double.infinity,
              height: 58,
              child: ElevatedButton.icon(
                onPressed: _isOpening ? null : _openCabinet,
                style: ElevatedButton.styleFrom(
                  backgroundColor: Colors.blue,
                  foregroundColor: Colors.white,
                  textStyle: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                icon: _isOpening
                    ? const SizedBox(
                        width: 22,
                        height: 22,
                        child: CircularProgressIndicator(
                          strokeWidth: 2.5,
                          color: Colors.white,
                        ),
                      )
                    : const Icon(Icons.lock_open),
                label: Text(_isOpening ? 'Opening...' : 'Open Cabinet'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

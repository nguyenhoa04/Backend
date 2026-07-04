import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'package:smart_vending_app/app/providers.dart';

/// Full-screen QR scanner using the device camera.
///
/// On a successful scan the provider parses the content:
/// - valid → navigates to `/qr-scan/result`
/// - invalid → shows an error overlay and keeps scanning
class QrScannerScreen extends ConsumerStatefulWidget {
  const QrScannerScreen({super.key});

  @override
  ConsumerState<QrScannerScreen> createState() => _QrScannerScreenState();
}

class _QrScannerScreenState extends ConsumerState<QrScannerScreen>
    with SingleTickerProviderStateMixin {
  late final MobileScannerController _cameraController;
  late final AnimationController _animController;

  bool _hasNavigated = false;
  String? _overlayError;
  bool _permissionDenied = false;

  @override
  void initState() {
    super.initState();
    ref.read(qrScanProvider).clear();
    _cameraController = MobileScannerController(
      detectionSpeed: DetectionSpeed.normal,
      facing: CameraFacing.back,
    );
    _animController = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 2),
    )..repeat(reverse: true);
  }

  @override
  void dispose() {
    _animController.dispose();
    _cameraController.dispose();
    super.dispose();
  }

  void _onDetect(BarcodeCapture capture) {
    if (_hasNavigated) return;

    final barcode = capture.barcodes.firstOrNull;
    if (barcode == null || barcode.rawValue == null) return;

    final result = ref.read(qrScanProvider).handleScan(barcode.rawValue!);

    if (result.isValid) {
      _hasNavigated = true;
      HapticFeedback.mediumImpact();
      _cameraController.stop();
      context.push('/qr-scan/result');
    } else {
      // Show error overlay; keep scanning after a short delay.
      HapticFeedback.lightImpact();
      setState(() => _overlayError = result.errorMessage);
      Future.delayed(const Duration(seconds: 3), () {
        if (mounted) setState(() => _overlayError = null);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(sessionProvider, (previous, next) {
      if (_hasNavigated || next.activeSession == null) return;
      _hasNavigated = true;
      _cameraController.stop();
      context.go('/home');
    });

    final theme = Theme.of(context);
    final scanRegionSize = MediaQuery.of(context).size.width * 0.7;

    return Scaffold(
      extendBodyBehindAppBar: true,
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        foregroundColor: Colors.white,
        elevation: 0,
        title: const Text('Scan QR Code'),
      ),
      body: Stack(
        children: [
          // ── Camera feed ───────────────────────────────────────
          MobileScanner(
            controller: _cameraController,
            onDetect: _onDetect,
            errorBuilder: (context, error, child) {
              if (error.errorCode == MobileScannerErrorCode.permissionDenied) {
                WidgetsBinding.instance.addPostFrameCallback((_) {
                  if (mounted) setState(() => _permissionDenied = true);
                });
              }
              return const SizedBox.shrink();
            },
          ),

          // ── If permission denied ──────────────────────────────
          if (_permissionDenied)
            Container(
              color: Colors.black87,
              child: Center(
                child: Padding(
                  padding: const EdgeInsets.all(32),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.camera_alt_outlined,
                        size: 64,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(height: 20),
                      Text(
                        'Camera Permission Required',
                        style: theme.textTheme.titleLarge?.copyWith(
                          color: Colors.white,
                          fontWeight: FontWeight.bold,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 12),
                      Text(
                        'Please allow camera access in your device settings to scan QR codes.',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: Colors.white70,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 24),
                      OutlinedButton.icon(
                        onPressed: () {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text(
                                'Please go to Settings → Privacy → Camera and enable access for this app.',
                              ),
                            ),
                          );
                        },
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.white,
                          side: const BorderSide(color: Colors.white54),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 24,
                            vertical: 14,
                          ),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12),
                          ),
                        ),
                        icon: const Icon(Icons.settings_outlined),
                        label: const Text('How to Enable'),
                      ),
                    ],
                  ),
                ),
              ),
            )
          else ...[
            // ── Scan overlay ──────────────────────────────────────
            CustomPaint(
              size: MediaQuery.of(context).size,
              painter: _ScanOverlayPainter(
                scanAreaSize: scanRegionSize,
                borderColor: theme.colorScheme.primary,
              ),
            ),

            // ── Animated scan line ────────────────────────────────
            Positioned.fill(
              child: Center(
                child: SizedBox(
                  width: scanRegionSize,
                  height: scanRegionSize,
                  child: AnimatedBuilder(
                    listenable: _animController,
                    builder: (context, child) {
                      return CustomPaint(
                        painter: _ScanLinePainter(
                          progress: _animController.value,
                          color: theme.colorScheme.primary,
                        ),
                      );
                    },
                  ),
                ),
              ),
            ),

            // ── Instruction text ──────────────────────────────────
            Positioned(
              bottom: 120,
              left: 0,
              right: 0,
              child: Text(
                'Point your camera at a QR code',
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyLarge?.copyWith(
                  color: Colors.white,
                  fontWeight: FontWeight.w500,
                  shadows: const [Shadow(blurRadius: 8, color: Colors.black54)],
                ),
              ),
            ),

            // ── Torch toggle ──────────────────────────────────────
            Positioned(
              bottom: 48,
              left: 0,
              right: 0,
              child: Center(
                child: IconButton(
                  onPressed: () => _cameraController.toggleTorch(),
                  icon: ValueListenableBuilder<MobileScannerState>(
                    valueListenable: _cameraController,
                    builder: (_, state, __) {
                      return Icon(
                        state.torchState == TorchState.on
                            ? Icons.flash_on
                            : Icons.flash_off,
                        color: Colors.white,
                        size: 28,
                      );
                    },
                  ),
                  style: IconButton.styleFrom(
                    backgroundColor: Colors.black38,
                    padding: const EdgeInsets.all(16),
                  ),
                ),
              ),
            ),
          ],

          // ── Error overlay ─────────────────────────────────────
          if (_overlayError != null)
            Positioned(
              bottom: 180,
              left: 32,
              right: 32,
              child: TweenAnimationBuilder<double>(
                tween: Tween(begin: 0.0, end: 1.0),
                duration: const Duration(milliseconds: 300),
                builder: (context, value, child) {
                  return Opacity(opacity: value, child: child);
                },
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 20,
                    vertical: 16,
                  ),
                  decoration: BoxDecoration(
                    color: Colors.red.shade800.withValues(alpha: 0.92),
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: Row(
                    children: [
                      const Icon(
                        Icons.warning_amber_rounded,
                        color: Colors.white,
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          _overlayError!,
                          style: const TextStyle(
                            color: Colors.white,
                            fontWeight: FontWeight.w500,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

// ── Custom painters ──────────────────────────────────────────────────────

/// Draws a translucent overlay with a clear rectangular cut-out in the
/// center, plus green corner brackets around the scan area.
class _ScanOverlayPainter extends CustomPainter {
  final double scanAreaSize;
  final Color borderColor;

  _ScanOverlayPainter({required this.scanAreaSize, required this.borderColor});

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final half = scanAreaSize / 2;
    final scanRect = Rect.fromCenter(
      center: center,
      width: scanAreaSize,
      height: scanAreaSize,
    );

    // Translucent overlay.
    final overlayPaint = Paint()..color = Colors.black.withValues(alpha: 0.55);
    canvas.drawPath(
      Path.combine(
        PathOperation.difference,
        Path()..addRect(Offset.zero & size),
        Path()..addRRect(
          RRect.fromRectAndRadius(scanRect, const Radius.circular(20)),
        ),
      ),
      overlayPaint,
    );

    // Corner brackets.
    const cornerLen = 28.0;
    const strokeWidth = 4.0;
    final cornerPaint = Paint()
      ..color = borderColor
      ..style = PaintingStyle.stroke
      ..strokeWidth = strokeWidth
      ..strokeCap = StrokeCap.round;

    final left = center.dx - half;
    final top = center.dy - half;
    final right = center.dx + half;
    final bottom = center.dy + half;

    // Top-left
    canvas.drawLine(
      Offset(left, top + cornerLen),
      Offset(left, top),
      cornerPaint,
    );
    canvas.drawLine(
      Offset(left, top),
      Offset(left + cornerLen, top),
      cornerPaint,
    );
    // Top-right
    canvas.drawLine(
      Offset(right - cornerLen, top),
      Offset(right, top),
      cornerPaint,
    );
    canvas.drawLine(
      Offset(right, top),
      Offset(right, top + cornerLen),
      cornerPaint,
    );
    // Bottom-left
    canvas.drawLine(
      Offset(left, bottom - cornerLen),
      Offset(left, bottom),
      cornerPaint,
    );
    canvas.drawLine(
      Offset(left, bottom),
      Offset(left + cornerLen, bottom),
      cornerPaint,
    );
    // Bottom-right
    canvas.drawLine(
      Offset(right - cornerLen, bottom),
      Offset(right, bottom),
      cornerPaint,
    );
    canvas.drawLine(
      Offset(right, bottom),
      Offset(right, bottom - cornerLen),
      cornerPaint,
    );
  }

  @override
  bool shouldRepaint(covariant _ScanOverlayPainter old) =>
      old.scanAreaSize != scanAreaSize || old.borderColor != borderColor;
}

/// Draws an animated horizontal scan line that bounces vertically.
class _ScanLinePainter extends CustomPainter {
  final double progress; // 0→1
  final Color color;

  _ScanLinePainter({required this.progress, required this.color});

  @override
  void paint(Canvas canvas, Size size) {
    final y = size.height * progress;
    final paint = Paint()
      ..shader = LinearGradient(
        colors: [
          color.withValues(alpha: 0),
          color.withValues(alpha: 0.6),
          color.withValues(alpha: 0),
        ],
      ).createShader(Rect.fromLTWH(0, y - 1, size.width, 2));

    canvas.drawRect(Rect.fromLTWH(0, y - 1, size.width, 2), paint);
  }

  @override
  bool shouldRepaint(covariant _ScanLinePainter old) =>
      old.progress != progress;
}

/// An [AnimatedBuilder] that rebuilds its [builder] every tick of [listenable].
class AnimatedBuilder extends StatelessWidget {
  final Listenable listenable;
  final Widget Function(BuildContext, Widget?) builder;
  final Widget? child;

  const AnimatedBuilder({
    super.key,
    required this.listenable,
    required this.builder,
    this.child,
  });

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: listenable,
      builder: (context, child) => builder(context, child),
      child: child,
    );
  }
}

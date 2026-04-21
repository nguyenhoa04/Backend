import 'package:flutter/material.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';

/// A compact banner that summarises cabinet device health.
///
/// Shows a loading shimmer when data hasn't loaded yet, and hides itself
/// entirely when there are no cabinets with issues.
class AdminCabinetStatusBanner extends StatelessWidget {
  const AdminCabinetStatusBanner({
    super.key,
    required this.cabinets,
    this.isLoading = false,
  });

  final List<AdminCabinetModel> cabinets;
  final bool isLoading;

  @override
  Widget build(BuildContext context) {
    if (isLoading) {
      return _LoadingSkeleton();
    }

    if (cabinets.isEmpty) return const SizedBox.shrink();

    final offline = cabinets.where((c) => c.status == 'inactive').toList();
    final maintenance =
        cabinets.where((c) => c.status == 'maintenance').toList();

    if (offline.isEmpty && maintenance.isEmpty) {
      return _HealthyBanner();
    }

    return Column(
      children: [
        if (offline.isNotEmpty)
          _AlertChip(
            icon: Icons.wifi_off_rounded,
            label: '${offline.length} cabinet(s) offline',
            color: const Color(0xFFEF4444),
            bgColor: const Color(0xFFFEF2F2),
          ),
        if (offline.isNotEmpty && maintenance.isNotEmpty)
          const SizedBox(height: 8),
        if (maintenance.isNotEmpty)
          _AlertChip(
            icon: Icons.build_rounded,
            label: '${maintenance.length} cabinet(s) in maintenance',
            color: const Color(0xFFF59E0B),
            bgColor: const Color(0xFFFFFBEB),
          ),
      ],
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────

class _HealthyBanner extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: const Color(0xFFECFDF5),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFFBBF7D0)),
      ),
      child: Row(
        children: [
          const Icon(
            Icons.check_circle_rounded,
            color: Color(0xFF1B9E5B),
            size: 18,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              'All cabinets are online and operational',
              style: const TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w600,
                color: Color(0xFF065F46),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _AlertChip extends StatelessWidget {
  const _AlertChip({
    required this.icon,
    required this.label,
    required this.color,
    required this.bgColor,
  });

  final IconData icon;
  final String label;
  final Color color;
  final Color bgColor;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: bgColor,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: color.withValues(alpha: 0.3)),
      ),
      child: Row(
        children: [
          Icon(icon, color: color, size: 18),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              label,
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w600,
                color: color,
              ),
            ),
          ),
          Icon(Icons.chevron_right_rounded, color: color, size: 18),
        ],
      ),
    );
  }
}

class _LoadingSkeleton extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return Container(
      height: 48,
      decoration: BoxDecoration(
        color: const Color(0xFFE8F0EE),
        borderRadius: BorderRadius.circular(14),
      ),
    );
  }
}

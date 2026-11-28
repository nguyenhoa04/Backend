import 'package:flutter/material.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';

/// Horizontal scrollable stat row — inspired by the reference design.
///
/// Derived from the already-loaded cabinet list.
/// For metrics that require dedicated endpoints (orders, sessions),
/// TODO markers are clearly placed.
class AdminStatRow extends StatelessWidget {
  const AdminStatRow({super.key, required this.cabinets});

  final List<AdminCabinetModel> cabinets;

  @override
  Widget build(BuildContext context) {
    final onlineCabinets = cabinets.where((c) => c.status == 'active').length;
    final offlineCabinets = cabinets.where((c) => c.status != 'active').length;
    final maintenanceCabinets = cabinets
        .where((c) => c.status == 'maintenance')
        .length;

    final stats = <_StatItem>[
      _StatItem(
        label: 'Tổng số\ntủ',
        value: cabinets.isEmpty ? '--' : '${cabinets.length}',
        color: const Color(0xFF1B9E5B),
        icon: Icons.kitchen_rounded,
        isLive: cabinets.isNotEmpty,
      ),
      _StatItem(
        label: 'Trực tuyến',
        value: cabinets.isEmpty ? '--' : '$onlineCabinets',
        color: const Color(0xFF1B9E5B),
        icon: Icons.wifi_rounded,
        isLive: cabinets.isNotEmpty,
      ),
      _StatItem(
        label: 'Ngoại tuyến',
        value: cabinets.isEmpty ? '--' : '$offlineCabinets',
        color: offlineCabinets > 0
            ? const Color(0xFFE53935)
            : const Color(0xFF9EAEAD),
        icon: Icons.wifi_off_rounded,
        isLive: cabinets.isNotEmpty,
      ),
      _StatItem(
        label: 'Bảo trì',
        value: cabinets.isEmpty ? '--' : '$maintenanceCabinets',
        color: maintenanceCabinets > 0
            ? const Color(0xFFF59E0B)
            : const Color(0xFF9EAEAD),
        icon: Icons.build_rounded,
        isLive: cabinets.isNotEmpty,
      ),
      // TODO: wire to a real orders endpoint when available
      _StatItem(
        label: 'Đơn chưa\nthanh toán',
        value: '–',
        color: const Color(0xFFE53935),
        icon: Icons.pending_actions_rounded,
        isLive: false,
        isMock: true,
      ),
      // TODO: wire to sessions endpoint when available
      _StatItem(
        label: 'Phiên đang\nhoạt động',
        value: '–',
        color: const Color(0xFF7C3AED),
        icon: Icons.shopping_cart_rounded,
        isLive: false,
        isMock: true,
      ),
    ];

    return SizedBox(
      height: 108 * MediaQuery.textScalerOf(context).scale(12) / 12,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(vertical: 8),
        itemCount: stats.length,
        separatorBuilder: (_, __) => const SizedBox(width: 10),
        itemBuilder: (_, i) => _StatCard(item: stats[i]),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────

class _StatItem {
  final String label;
  final String value;
  final Color color;
  final IconData icon;
  final bool isLive;
  final bool isMock;

  const _StatItem({
    required this.label,
    required this.value,
    required this.color,
    required this.icon,
    this.isLive = true,
    this.isMock = false,
  });
}

class _StatCard extends StatelessWidget {
  const _StatCard({required this.item});

  final _StatItem item;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 100 * MediaQuery.textScalerOf(context).scale(12) / 12,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.05),
            blurRadius: 10,
            offset: const Offset(0, 3),
          ),
        ],
        border: item.isMock
            ? Border.all(
                color: const Color(0xFFE0E7E6),
                width: 1,
                style: BorderStyle.solid,
              )
            : null,
      ),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          // Value
          Text(
            item.value,
            style: TextStyle(
              fontSize: 22,
              fontWeight: FontWeight.w800,
              color: item.color,
              height: 1.0,
            ),
          ),
          const SizedBox(height: 4),
          // Label
          Text(
            item.label,
            textAlign: TextAlign.center,
            style: const TextStyle(
              fontSize: 10,
              fontWeight: FontWeight.w500,
              color: Color(0xFF6B7B78),
              height: 1.2,
            ),
          ),
        ],
      ),
    );
  }
}

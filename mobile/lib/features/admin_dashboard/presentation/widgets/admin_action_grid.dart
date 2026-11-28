import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/admin_cabinet_model.dart';

/// Quick-action grid — maps to real existing admin routes.
///
/// Grid layout: 3 columns (compact) similar to the reference design.
/// Each tile navigates to an existing admin screen.
class AdminActionGrid extends StatelessWidget {
  const AdminActionGrid({super.key, required this.cabinets});

  final List<AdminCabinetModel> cabinets;

  @override
  Widget build(BuildContext context) {
    final tiles = _buildTiles(context);

    return LayoutBuilder(
      builder: (context, constraints) => GridView.builder(
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
          crossAxisCount: constraints.maxWidth < 400 ? 2 : 3,
          mainAxisSpacing: 12,
          crossAxisSpacing: 12,
          mainAxisExtent: 156 * MediaQuery.textScalerOf(context).scale(12) / 12,
        ),
        itemCount: tiles.length,
        itemBuilder: (_, i) => _ActionTile(tile: tiles[i]),
      ),
    );
  }

  List<_TileData> _buildTiles(BuildContext context) {
    final firstCabinetId = cabinets.isNotEmpty ? cabinets.first.id : null;

    return [
      _TileData(
        label: 'Tủ bán hàng',
        icon: Icons.kitchen_rounded,
        color: const Color(0xFF1B9E5B),
        bgColor: const Color(0xFFE8F5EF),
        onTap: () => context.push('/admin/cabinets'),
        badge: cabinets.isNotEmpty ? '${cabinets.length}' : null,
      ),
      _TileData(
        label: 'Tồn kho',
        icon: Icons.inventory_2_rounded,
        color: const Color(0xFF0A7E4D),
        bgColor: const Color(0xFFE0F2EC),
        onTap: () => context.push('/admin/cabinets'),
        description: 'Xem tồn kho',
      ),
      _TileData(
        label: 'Sản phẩm',
        icon: Icons.category_rounded,
        color: const Color(0xFFDB2777),
        bgColor: const Color(0xFFFDF2F8),
        onTap: () => context.push('/admin/products'),
        description: 'Quản lý danh mục',
      ),
      _TileData(
        label: 'Biến động kho',
        icon: Icons.swap_vert_circle_rounded,
        color: const Color(0xFF0F766E),
        bgColor: const Color(0xFFCCFBF1),
        onTap: () => context.push('/admin/inventory-movements'),
        description: 'Kiểm tra tồn kho',
      ),
      _TileData(
        label: 'Người dùng',
        icon: Icons.manage_accounts_rounded,
        color: const Color(0xFF4F46E5),
        bgColor: const Color(0xFFEEF2FF),
        onTap: () => context.push('/admin/users'),
        description: 'Vai trò và quyền',
      ),
      _TileData(
        label: 'Bổ sung hàng',
        icon: Icons.add_box_rounded,
        color: const Color(0xFF2563EB),
        bgColor: const Color(0xFFEFF6FF),
        onTap: () {
          // Navigate to cabinet list so admin selects which to refill
          context.push('/admin/cabinets');
        },
        description: 'Bổ sung hàng',
      ),
      _TileData(
        label: 'Lịch sử\nbổ sung hàng',
        icon: Icons.history_rounded,
        color: const Color(0xFF7C3AED),
        bgColor: const Color(0xFFF5F3FF),
        onTap: () {
          if (firstCabinetId != null) {
            context.push('/admin/cabinets/$firstCabinetId/refill-logs');
          } else {
            context.push('/admin/cabinets');
          }
        },
      ),
      _TileData(
        label: 'Đơn hàng',
        icon: Icons.receipt_long_rounded,
        color: const Color(0xFFD97706),
        bgColor: const Color(0xFFFFFBEB),
        onTap: () => context.push('/orders'),
        // TODO: add badge with unpaid order count when orders endpoint has filter
      ),
      _TileData(
        label: 'Phiên mua sắm',
        icon: Icons.shopping_cart_rounded,
        color: const Color(0xFF0891B2),
        bgColor: const Color(0xFFECFEFF),
        onTap: () => context.push('/admin/sessions'),
      ),
      _TileData(
        label: 'Quét mã QR',
        icon: Icons.qr_code_scanner_rounded,
        color: const Color(0xFF059669),
        bgColor: const Color(0xFFECFDF5),
        onTap: () => context.push('/qr-scan'),
        description: 'Quét thiết bị',
      ),
      _TileData(
        label: 'Tài khoản',
        icon: Icons.person_rounded,
        color: const Color(0xFF64748B),
        bgColor: const Color(0xFFF1F5F9),
        onTap: () => context.push('/profile'),
      ),
    ];
  }
}

// ─────────────────────────────────────────────────────────────────────────────

class _TileData {
  final String label;
  final IconData icon;
  final Color color;
  final Color bgColor;
  final VoidCallback onTap;
  final String? badge;
  final String? description;

  const _TileData({
    required this.label,
    required this.icon,
    required this.color,
    required this.bgColor,
    required this.onTap,
    this.badge,
    this.description,
  });
}

class _ActionTile extends StatelessWidget {
  const _ActionTile({required this.tile});

  final _TileData tile;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(18),
      elevation: 0,
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: tile.onTap,
        splashColor: tile.color.withValues(alpha: 0.1),
        highlightColor: tile.color.withValues(alpha: 0.05),
        child: Container(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: const Color(0xFFE8EEF0), width: 1),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: 0.04),
                blurRadius: 8,
                offset: const Offset(0, 2),
              ),
            ],
          ),
          padding: const EdgeInsets.all(12),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              // Icon circle
              Stack(
                clipBehavior: Clip.none,
                children: [
                  Container(
                    width: 48,
                    height: 48,
                    decoration: BoxDecoration(
                      color: tile.bgColor,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(tile.icon, color: tile.color, size: 24),
                  ),
                  if (tile.badge != null)
                    Positioned(
                      right: -4,
                      top: -4,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 5,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: tile.color,
                          borderRadius: BorderRadius.circular(99),
                        ),
                        child: Text(
                          tile.badge!,
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 9,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 8),
              // Label
              Text(
                tile.label,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: Color(0xFF1A2E23),
                  height: 1.2,
                ),
              ),
              if (tile.description != null) ...[
                const SizedBox(height: 2),
                Text(
                  tile.description!,
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w400,
                    color: Color(0xFF9EAEAD),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

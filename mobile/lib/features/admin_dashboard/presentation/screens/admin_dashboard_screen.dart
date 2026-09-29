import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/widgets/admin_stat_row.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/widgets/admin_action_grid.dart';
import 'package:smart_vending_app/features/admin_dashboard/presentation/widgets/admin_cabinet_status_banner.dart';

/// The redesigned Admin Dashboard — entry point for all admin flows.
///
/// Replaces the old direct-to-cabinet-list landing.
/// Customer flows are completely unchanged.
class AdminDashboardScreen extends ConsumerStatefulWidget {
  const AdminDashboardScreen({super.key});

  @override
  ConsumerState<AdminDashboardScreen> createState() =>
      _AdminDashboardScreenState();
}

class _AdminDashboardScreenState extends ConsumerState<AdminDashboardScreen> {
  @override
  void initState() {
    super.initState();
    // Load cabinets in background so stat cards can derive data.
    Future.microtask(() {
      ref.read(adminInventoryProvider).loadCabinets();
    });
  }

  Future<void> _refresh() async {
    await ref.read(adminInventoryProvider).loadCabinets(refresh: true);
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(authProvider).user;
    final adminInventory = ref.watch(adminInventoryProvider);

    return Scaffold(
      backgroundColor: const Color(0xFFF0F4F3),
      body: RefreshIndicator(
        onRefresh: _refresh,
        color: const Color(0xFF1B9E5B),
        child: CustomScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          slivers: [
            // ── Hero header ──────────────────────────────────────
            SliverToBoxAdapter(
              child: _AdminHeroHeader(
                adminName: user?.fullName ?? 'Admin',
                adminEmail: user?.email ?? '',
                onLogout: () async {
                  await ref.read(authProvider).logout();
                  if (context.mounted) context.go('/login');
                },
              ),
            ),

            // ── Stat row ─────────────────────────────────────────
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                child: AdminStatRow(cabinets: adminInventory.cabinets),
              ),
            ),

            // ── Cabinet status banner (online / offline) ─────────
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: AdminCabinetStatusBanner(
                  cabinets: adminInventory.cabinets,
                  isLoading: adminInventory.isCabinetsLoading &&
                      !adminInventory.hasLoadedCabinets,
                ),
              ),
            ),

            const SliverToBoxAdapter(child: SizedBox(height: 20)),

            // ── Section label ─────────────────────────────────────
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(20, 0, 20, 12),
                child: Text(
                  'Quick Actions',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: const Color(0xFF1A2E23),
                      ),
                ),
              ),
            ),

            // ── Quick action grid ─────────────────────────────────
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: AdminActionGrid(
                  cabinets: adminInventory.cabinets,
                ),
              ),
            ),

            const SliverToBoxAdapter(child: SizedBox(height: 32)),
          ],
        ),
      ),

      // ── Bottom navigation ─────────────────────────────────────
      bottomNavigationBar: _AdminBottomNav(
        currentIndex: 0,
        onTap: (index) {
          switch (index) {
            case 0:
              break; // already on dashboard
            case 1:
              context.push('/admin/cabinets');
            case 2:
              // Navigate to refill — pick first cabinet if available
              if (adminInventory.cabinets.isNotEmpty) {
                context.push(
                  '/admin/cabinets/${adminInventory.cabinets.first.id}/refill',
                );
              } else {
                context.push('/admin/cabinets');
              }
            case 3:
              context.push('/orders');
            case 4:
              context.push('/profile');
          }
        },
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Hero header widget
// ─────────────────────────────────────────────────────────────────────────────

class _AdminHeroHeader extends StatelessWidget {
  const _AdminHeroHeader({
    required this.adminName,
    required this.adminEmail,
    required this.onLogout,
  });

  final String adminName;
  final String adminEmail;
  final VoidCallback onLogout;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          colors: [Color(0xFF1B9E5B), Color(0xFF0A7E4D)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.only(
          bottomLeft: Radius.circular(28),
          bottomRight: Radius.circular(28),
        ),
      ),
      child: SafeArea(
        bottom: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  // Avatar
                  Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.2),
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: Colors.white.withValues(alpha: 0.4),
                        width: 2,
                      ),
                    ),
                    child: const Icon(
                      Icons.admin_panel_settings_rounded,
                      color: Colors.white,
                      size: 24,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Smart Vending',
                          style: Theme.of(context)
                              .textTheme
                              .bodySmall
                              ?.copyWith(
                                color: Colors.white.withValues(alpha: 0.8),
                                fontWeight: FontWeight.w500,
                              ),
                        ),
                        Text(
                          adminName,
                          style: Theme.of(context)
                              .textTheme
                              .titleMedium
                              ?.copyWith(
                                color: Colors.white,
                                fontWeight: FontWeight.w700,
                              ),
                        ),
                      ],
                    ),
                  ),
                  // Logout
                  IconButton(
                    onPressed: onLogout,
                    tooltip: 'Logout',
                    style: IconButton.styleFrom(
                      backgroundColor: Colors.white.withValues(alpha: 0.15),
                      foregroundColor: Colors.white,
                    ),
                    icon: const Icon(Icons.logout_rounded, size: 20),
                  ),
                ],
              ),
              const SizedBox(height: 20),

              // Admin panel label
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.25),
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 8,
                      height: 8,
                      decoration: const BoxDecoration(
                        color: Color(0xFF7FFFC4),
                        shape: BoxShape.circle,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Text(
                      'Admin Control Panel',
                      style: Theme.of(context).textTheme.labelMedium?.copyWith(
                            color: Colors.white,
                            fontWeight: FontWeight.w600,
                          ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Bottom navigation bar
// ─────────────────────────────────────────────────────────────────────────────

class _AdminBottomNav extends StatelessWidget {
  const _AdminBottomNav({
    required this.currentIndex,
    required this.onTap,
  });

  final int currentIndex;
  final ValueChanged<int> onTap;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.08),
            blurRadius: 16,
            offset: const Offset(0, -4),
          ),
        ],
      ),
      child: BottomNavigationBar(
        currentIndex: currentIndex,
        onTap: onTap,
        type: BottomNavigationBarType.fixed,
        backgroundColor: Colors.white,
        selectedItemColor: const Color(0xFF1B9E5B),
        unselectedItemColor: const Color(0xFF9EAEAD),
        selectedLabelStyle: const TextStyle(
          fontWeight: FontWeight.w700,
          fontSize: 11,
        ),
        unselectedLabelStyle: const TextStyle(
          fontWeight: FontWeight.w500,
          fontSize: 11,
        ),
        elevation: 0,
        items: const [
          BottomNavigationBarItem(
            icon: Icon(Icons.dashboard_outlined),
            activeIcon: Icon(Icons.dashboard_rounded),
            label: 'Dashboard',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.kitchen_outlined),
            activeIcon: Icon(Icons.kitchen_rounded),
            label: 'Cabinets',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.add_box_outlined),
            activeIcon: Icon(Icons.add_box_rounded),
            label: 'Refill',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.receipt_long_outlined),
            activeIcon: Icon(Icons.receipt_long_rounded),
            label: 'Orders',
          ),
          BottomNavigationBarItem(
            icon: Icon(Icons.person_outline_rounded),
            activeIcon: Icon(Icons.person_rounded),
            label: 'Profile',
          ),
        ],
      ),
    );
  }
}

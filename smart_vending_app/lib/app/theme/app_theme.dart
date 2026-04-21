import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Material 3 app-wide theme — Smart Vending Cabinet edition.
///
/// Design language: clean, soft, retail-companion feel.
/// • Primary: fresh-green brand (#1B9E5B)
/// • Accent warmth for session states (amber/teal)
/// • Generous rounded corners, subtle shadows, no hard borders.
class AppTheme {
  AppTheme._();

  // ── Brand palette ─────────────────────────────────────────────
  static const Color primary = Color(0xFF1B9E5B);
  static const Color primaryDark = Color(0xFF0F7A43);
  static const Color primaryLight = Color(0xFFE8F7EF);

  static const Color secondaryTeal = Color(0xFF00897B);
  static const Color accentAmber = Color(0xFFFFB300);

  static const Color surface = Color(0xFFF5F7FA);
  static const Color surfaceCard = Color(0xFFFFFFFF);
  static const Color surfaceDim = Color(0xFFEEF0F4);

  static const Color textPrimary = Color(0xFF0D1B2A);
  static const Color textSecondary = Color(0xFF6B7280);
  static const Color textHint = Color(0xFFAEB5BF);

  // ── Session status semantic colors ────────────────────────────
  static const Color statusAuthorized = Color(0xFF3B82F6); // blue
  static const Color statusUnlocked = Color(0xFF8B5CF6); // purple
  static const Color statusShopping = Color(0xFFFF7043); // deep orange
  static const Color statusPendingCheckout = Color(0xFFFFB300); // amber
  static const Color statusCompleted = Color(0xFF1B9E5B); // green
  static const Color statusCancelled = Color(0xFFEF4444); // red
  static const Color statusFailed = Color(0xFFEF4444); // red
  static const Color statusDefault = Color(0xFF9CA3AF); // grey

  static const Color _error = Color(0xFFD32F2F);

  // ── Color scheme ─────────────────────────────────────────────
  static final ColorScheme _lightScheme = ColorScheme.fromSeed(
    seedColor: primary,
    primary: primary,
    secondary: secondaryTeal,
    surface: surface,
    error: _error,
    brightness: Brightness.light,
  );

  // ── Theme ─────────────────────────────────────────────────────
  static ThemeData get light => ThemeData(
    useMaterial3: true,
    colorScheme: _lightScheme,
    scaffoldBackgroundColor: surface,

    // Typography
    fontFamily: 'Roboto',
    textTheme: const TextTheme(
      displayLarge: TextStyle(
        fontSize: 32,
        fontWeight: FontWeight.w800,
        color: textPrimary,
        letterSpacing: -0.5,
      ),
      displayMedium: TextStyle(
        fontSize: 28,
        fontWeight: FontWeight.w700,
        color: textPrimary,
        letterSpacing: -0.3,
      ),
      headlineLarge: TextStyle(
        fontSize: 24,
        fontWeight: FontWeight.w700,
        color: textPrimary,
      ),
      headlineMedium: TextStyle(
        fontSize: 20,
        fontWeight: FontWeight.w700,
        color: textPrimary,
      ),
      headlineSmall: TextStyle(
        fontSize: 18,
        fontWeight: FontWeight.w600,
        color: textPrimary,
      ),
      titleLarge: TextStyle(
        fontSize: 16,
        fontWeight: FontWeight.w600,
        color: textPrimary,
      ),
      titleMedium: TextStyle(
        fontSize: 14,
        fontWeight: FontWeight.w600,
        color: textPrimary,
      ),
      titleSmall: TextStyle(
        fontSize: 13,
        fontWeight: FontWeight.w500,
        color: textPrimary,
      ),
      bodyLarge: TextStyle(fontSize: 16, color: textPrimary),
      bodyMedium: TextStyle(fontSize: 14, color: textSecondary),
      bodySmall: TextStyle(fontSize: 12, color: textHint),
      labelLarge: TextStyle(
        fontSize: 13,
        fontWeight: FontWeight.w600,
        color: textPrimary,
        letterSpacing: 0.1,
      ),
      labelSmall: TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.w500,
        color: textHint,
        letterSpacing: 0.5,
      ),
    ),

    // AppBar
    appBarTheme: AppBarTheme(
      backgroundColor: surface,
      foregroundColor: textPrimary,
      centerTitle: false,
      elevation: 0,
      scrolledUnderElevation: 0,
      systemOverlayStyle: SystemUiOverlayStyle.dark,
      titleTextStyle: const TextStyle(
        fontSize: 18,
        fontWeight: FontWeight.w700,
        color: textPrimary,
      ),
    ),

    // Elevated Button
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: primary,
        foregroundColor: Colors.white,
        minimumSize: const Size.fromHeight(52),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
        ),
        elevation: 0,
        textStyle: const TextStyle(
          fontSize: 15,
          fontWeight: FontWeight.w600,
          letterSpacing: 0.1,
        ),
      ),
    ),

    // Outlined Button
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: primary,
        side: const BorderSide(color: primary, width: 1.5),
        minimumSize: const Size.fromHeight(52),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
        ),
        textStyle: const TextStyle(
          fontSize: 15,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),

    // Text Button
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: primary,
        textStyle: const TextStyle(
          fontSize: 14,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),

    // Input
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: surfaceCard,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide.none,
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Color(0xFFE5E7EB), width: 1),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: primary, width: 2),
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      hintStyle: const TextStyle(color: textHint, fontSize: 14),
    ),

    // Card
    cardTheme: CardThemeData(
      elevation: 0,
      color: surfaceCard,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: const BorderSide(color: Color(0xFFEEF0F4), width: 1),
      ),
      margin: EdgeInsets.zero,
    ),

    // Chip
    chipTheme: ChipThemeData(
      backgroundColor: surfaceDim,
      selectedColor: primaryLight,
      labelStyle: const TextStyle(
        fontSize: 13,
        fontWeight: FontWeight.w500,
        color: textPrimary,
      ),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
    ),

    // Divider
    dividerTheme: const DividerThemeData(
      color: Color(0xFFEEF0F4),
      thickness: 1,
      space: 1,
    ),

    // BottomNavBar
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: surfaceCard,
      elevation: 0,
      indicatorColor: primaryLight,
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        if (states.contains(WidgetState.selected)) {
          return const TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: primary,
          );
        }
        return const TextStyle(fontSize: 12, color: textSecondary);
      }),
      iconTheme: WidgetStateProperty.resolveWith((states) {
        if (states.contains(WidgetState.selected)) {
          return const IconThemeData(color: primary, size: 22);
        }
        return const IconThemeData(color: textSecondary, size: 22);
      }),
    ),
  );

  // ── Session status helpers ─────────────────────────────────────
  static Color sessionStatusColor(String status) {
    switch (status) {
      case 'authorized':
        return statusAuthorized;
      case 'unlocked':
        return statusUnlocked;
      case 'shopping':
        return statusShopping;
      case 'pending_checkout':
        return statusPendingCheckout;
      case 'completed':
        return statusCompleted;
      case 'cancelled':
      case 'failed':
        return statusCancelled;
      default:
        return statusDefault;
    }
  }

  static IconData sessionStatusIcon(String status) {
    switch (status) {
      case 'authorized':
        return Icons.verified_outlined;
      case 'unlocked':
        return Icons.lock_open_outlined;
      case 'shopping':
        return Icons.shopping_bag_outlined;
      case 'pending_checkout':
        return Icons.hourglass_top_outlined;
      case 'completed':
        return Icons.check_circle_outline;
      case 'cancelled':
        return Icons.cancel_outlined;
      case 'failed':
        return Icons.error_outline;
      default:
        return Icons.circle_outlined;
    }
  }

  static String sessionStatusLabel(String status) {
    switch (status) {
      case 'created':
        return 'Pending';
      case 'authorized':
        return 'Authorized';
      case 'unlocked':
        return 'Cabinet Open';
      case 'shopping':
        return 'Shopping';
      case 'pending_checkout':
        return 'Checking Out…';
      case 'completed':
        return 'Completed';
      case 'cancelled':
        return 'Cancelled';
      case 'failed':
        return 'Failed';
      default:
        return status.toUpperCase();
    }
  }
}

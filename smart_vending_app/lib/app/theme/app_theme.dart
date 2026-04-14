import 'package:flutter/material.dart';

/// Material 3 app‑wide theme.
class AppTheme {
  AppTheme._();

  // ── Brand colors ─────────────────────────────────────────────
  static const Color _primary = Color(0xFF1B9E5B); // green accent
  static const Color _secondary = Color(0xFF0A7E4D);
  static const Color _surface = Color(0xFFF6F8FA);
  static const Color _error = Color(0xFFD32F2F);

  static final ColorScheme _lightScheme = ColorScheme.fromSeed(
    seedColor: _primary,
    primary: _primary,
    secondary: _secondary,
    surface: _surface,
    error: _error,
    brightness: Brightness.light,
  );

  static ThemeData get light => ThemeData(
    useMaterial3: true,
    colorScheme: _lightScheme,
    scaffoldBackgroundColor: _surface,
    appBarTheme: AppBarTheme(
      backgroundColor: _primary,
      foregroundColor: Colors.white,
      centerTitle: true,
      elevation: 0,
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: _primary,
        foregroundColor: Colors.white,
        minimumSize: const Size.fromHeight(48),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide.none,
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
    ),
    cardTheme: CardThemeData(
      elevation: 1,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
    ),
  );
}

import 'package:intl/intl.dart';

/// Shared number/date formatters.
///
/// Building a [NumberFormat] or [DateFormat] parses its pattern and loads
/// locale data, so reuse these instances instead of creating new ones in
/// `build()` methods or list tiles.
class AppFormatters {
  AppFormatters._();

  // ── Numbers ──────────────────────────────────────────────────
  /// Grouped integer amount, e.g. `50.000` (pattern `#,###`, `vi_VN`).
  static final NumberFormat currency = NumberFormat('#,###', 'vi_VN');

  // ── Dates ────────────────────────────────────────────────────
  /// `dd/MM/yyyy HH:mm`
  static final DateFormat dateTime = DateFormat('dd/MM/yyyy HH:mm');

  /// `HH:mm`
  static final DateFormat time = DateFormat('HH:mm');

  /// `dd MMM · HH:mm`
  static final DateFormat dayMonthTime = DateFormat('dd MMM · HH:mm');

  /// `dd MMM yyyy • HH:mm`
  static final DateFormat dayMonthYearTimeBullet = DateFormat(
    'dd MMM yyyy • HH:mm',
  );

  /// `dd MMM yyyy, HH:mm`
  static final DateFormat dayMonthYearTimeComma = DateFormat(
    'dd MMM yyyy, HH:mm',
  );
}

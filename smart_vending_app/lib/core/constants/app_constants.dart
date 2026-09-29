/// Application-wide constants.
///
/// Keep backend-related values here so they are easy to change
/// when moving between dev / staging / production environments.
class AppConstants {
  AppConstants._();

  // ── Backend ──────────────────────────────────────────────────
  // Default to the current LAN host so physical devices can reach the backend.
  // Override at build/run time with:
  // flutter run --dart-define=BASE_URL=http://<your-lan-ip>:8000
  static const String baseUrl = String.fromEnvironment(
    'BASE_URL',
    defaultValue: 'http://192.168.0.102:8000',
  );
  static const String apiPrefix = String.fromEnvironment(
    'API_PREFIX',
    defaultValue: '/api/v1',
  );
  static const String demoCabinetCode = String.fromEnvironment(
    'DEMO_CABINET_CODE',
    defaultValue: 'CAB-DEMO-001',
  );
  static const String demoDeviceCode = String.fromEnvironment(
    'DEMO_DEVICE_CODE',
    defaultValue: 'PI-CAB-DEMO-001',
  );
  static const String demoDeviceKey = String.fromEnvironment(
    'DEMO_DEVICE_KEY',
    defaultValue: 'demo-key-cab-demo-001',
  );
  static const String demoDeviceType = 'raspberry_pi';

  // ── Timeouts ─────────────────────────────────────────────────
  static const Duration connectTimeout = Duration(seconds: 10);
  static const Duration receiveTimeout = Duration(seconds: 15);

  // ── App Info ──────────────────────────────────────────────────
  static const String appName = 'Smart Vending';
  static const String currency = 'VND';
}

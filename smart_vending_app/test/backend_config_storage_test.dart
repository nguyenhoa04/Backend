import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';

void main() {
  group('BackendConfigStorage.normalizeBaseUrl', () {
    test('adds a default http scheme', () {
      expect(
        BackendConfigStorage.normalizeBaseUrl('192.168.1.108:8000'),
        'http://192.168.1.108:8000',
      );
    });

    test('strips a trailing slash', () {
      expect(
        BackendConfigStorage.normalizeBaseUrl('http://192.168.1.108:8000/'),
        'http://192.168.1.108:8000',
      );
    });

    test('preserves deployment path prefixes', () {
      expect(
        BackendConfigStorage.normalizeBaseUrl(
          'https://example.com/smart-vending/',
        ),
        'https://example.com/smart-vending',
      );
    });

    test('builds API URL without duplicating api prefix', () {
      expect(
        BackendConfigStorage.apiBaseUrl('http://192.168.1.108:8000'),
        'http://192.168.1.108:8000/api/v1',
      );
      expect(
        BackendConfigStorage.apiBaseUrl('http://192.168.1.108:8000/api/v1'),
        'http://192.168.1.108:8000/api/v1',
      );
    });

    test('rejects invalid input', () {
      expect(BackendConfigStorage.normalizeBaseUrl(''), isNull);
      expect(
        BackendConfigStorage.normalizeBaseUrl('ftp://example.com'),
        isNull,
      );
      expect(BackendConfigStorage.normalizeBaseUrl('http:///'), isNull);
    });
  });
}

/// Base exception for all app-level errors.
class AppException implements Exception {
  final String message;
  final String? errorCode;
  final int? statusCode;
  final Map<String, dynamic>? details;

  const AppException({
    required this.message,
    this.errorCode,
    this.statusCode,
    this.details,
  });

  @override
  String toString() => 'AppException($statusCode): [$errorCode] $message';
}

/// Thrown when the server returns a validation / business error.
class ApiException extends AppException {
  const ApiException({
    required super.message,
    super.errorCode,
    super.statusCode,
    super.details,
  });
}

/// Thrown when the network is unreachable.
class NetworkException extends AppException {
  const NetworkException({
    super.message = 'Network error. Please check your connection.',
  });
}

/// Thrown when a request times out.
class TimeoutException extends AppException {
  const TimeoutException({
    super.message = 'Request timed out. Please try again.',
  });
}

/// Thrown when the user is not authenticated.
class UnauthorizedException extends AppException {
  const UnauthorizedException({
    super.message = 'Unauthorized. Please log in again.',
    super.statusCode = 401,
  });
}

class AppError(Exception):
    pass


class NotFoundError(AppError):
    pass


class ConflictError(AppError):
    pass


class BusinessValidationError(AppError):
    pass


class TokenExpiredError(BusinessValidationError):
    pass


class TokenAlreadyUsedError(BusinessValidationError):
    pass


class TokenRevokedError(BusinessValidationError):
    pass


class PayosNotConfiguredError(AppError):
    pass


class PayosGatewayError(AppError):
    pass


class InvalidPayosWebhookError(AppError):
    pass

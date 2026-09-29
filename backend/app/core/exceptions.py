class AppError(Exception):
    """Base class for domain errors. Subclasses set the HTTP status the API layer returns."""

    status_code: int = 400


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class BusinessValidationError(AppError):
    status_code = 400


class TokenExpiredError(BusinessValidationError):
    pass


class TokenAlreadyUsedError(BusinessValidationError):
    pass


class TokenRevokedError(BusinessValidationError):
    pass

class AppError(Exception):
    pass


class UnlockValidationError(AppError):
    def __init__(self, code: str, message: str, status_code: int, **details) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    pass


class ConflictError(AppError):
    pass


class InvalidStateTransitionError(ConflictError):
    def __init__(
        self,
        *,
        entity_type: str,
        entity_id: object | None,
        current_state: object,
        target_state: object,
        reason: str,
    ) -> None:
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.current_state = current_state
        self.target_state = target_state
        self.reason = reason
        super().__init__(reason)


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

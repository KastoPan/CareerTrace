class CopilotError(Exception):
    code = "COPILOT_ERROR"
    status_code = 400
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class CopilotNotFoundError(CopilotError):
    code = "NOT_FOUND"
    status_code = 404


class InvalidInputError(CopilotError):
    code = "INVALID_INPUT"
    status_code = 400


class ConversationUnavailableError(CopilotError):
    code = "CONVERSATION_UNAVAILABLE"
    status_code = 409


class ActiveRunError(CopilotError):
    code = "RUN_ALREADY_ACTIVE"
    status_code = 409


class IdempotencyConflictError(CopilotError):
    code = "IDEMPOTENCY_CONFLICT"
    status_code = 409


class StaleRevisionError(CopilotError):
    code = "STALE_INPUT"
    status_code = 409


class InvalidRunStateError(CopilotError):
    code = "INVALID_RUN_STATE"
    status_code = 409

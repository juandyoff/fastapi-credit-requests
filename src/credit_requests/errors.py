class AppError(Exception):
    """An expected failure. `code` is part of the API contract; `detail` is for people."""

    status = 400
    code = "BAD_REQUEST"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class NotAuthenticated(AppError):
    status = 401
    code = "NOT_AUTHENTICATED"


class NotAllowed(AppError):
    status = 403
    code = "NOT_ALLOWED"


class NotFound(AppError):
    status = 404
    code = "NOT_FOUND"


class InvalidTransition(AppError):
    status = 409
    code = "INVALID_TRANSITION"


class StaleVersion(AppError):
    status = 409
    code = "STALE_VERSION"


class DuplicateRequest(AppError):
    status = 409
    code = "OPEN_REQUEST_EXISTS"


class ReasonRequired(AppError):
    status = 422
    code = "REASON_REQUIRED"

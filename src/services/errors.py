"""Exceptions raised by services and translated to HTTP responses by controllers."""


class ServiceError(Exception):
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ServiceError):
    status_code = 400


class PermissionDenied(ServiceError):
    status_code = 403

    def __init__(self, message: str = "You do not have permission to do that."):
        super().__init__(message)


class NotFound(ServiceError):
    status_code = 404

    def __init__(self, message: str = "Not found."):
        super().__init__(message)


class Conflict(ServiceError):
    status_code = 409

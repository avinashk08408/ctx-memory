"""Errors whose messages are written for the person using CTX."""


class CTXError(Exception):
    """A problem the user can understand and act on. The message is safe to show."""

    status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(CTXError):
    status = 404

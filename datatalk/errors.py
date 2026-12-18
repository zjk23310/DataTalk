"""Errors whose messages can be returned to the local client."""


class DataError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status

    def as_dict(self) -> dict[str, str]:
        return {"status": "error", "code": self.code, "message": self.message}

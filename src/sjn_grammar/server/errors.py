"""Structured transport errors for the optional HTTP API."""


class APIError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        details: object = None,
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)

    def payload(self) -> dict[str, object]:
        error: dict[str, object] = {
            "code": self.code,
            "message": self.message,
            "type": "server_error" if self.status >= 500 else "invalid_request_error",
        }
        if self.details is not None:
            error["details"] = self.details
        return {"error": error}


def deadline_error() -> APIError:
    return APIError(504, "timeout", "Request exceeded the configured deadline.")

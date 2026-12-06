"""Errores del SDK de Inter-Pay."""

from typing import Optional


class InterPayError(Exception):
    """Base de todos los errores del SDK."""


class APIError(InterPayError):
    """La API respondió con un error (por ejemplo, parameter_invalid)."""

    def __init__(
        self,
        message: str,
        status: int,
        type: str,
        code: str,
        param: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.type = type
        self.code = code
        self.param = param
        self.request_id = request_id

    def __repr__(self) -> str:
        return "APIError(status=%d, code=%r, param=%r, request_id=%r, message=%r)" % (
            self.status, self.code, self.param, self.request_id, self.message)


class APIConnectionError(InterPayError):
    """No se pudo hablar con la API (red, DNS, TLS o tiempo de espera)."""


class SignatureError(InterPayError):
    """La firma de un webhook no es válida o es demasiado vieja."""

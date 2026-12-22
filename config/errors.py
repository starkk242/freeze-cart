from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class DomainError(Exception):
    """A rule was broken. Services raise it with a code and know nothing of HTTP."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# Codes not listed here answer 400.
STATUS = {
    "insufficient_stock": 409,
    "hold_expired": 409,
    "not_found": 404,
    "no_active_model": 404,
    "model_not_trained": 503,
}


def exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return Response({"error": exc.code}, status=STATUS.get(exc.code, 400))
    response = drf_exception_handler(exc, context)
    if response is not None:
        code = getattr(exc, "default_code", "error")
        response.data = {"error": "invalid_request" if response.status_code == 400 else code}
    return response

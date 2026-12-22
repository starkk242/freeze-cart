from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import JSONParser

MAX_BODY_BYTES = 64 * 1024  # the largest valid request is well under 1 KB


class PayloadTooLarge(APIException):
    status_code = 413
    default_code = "payload_too_large"


class SafeJSONParser(JSONParser):
    """Refuse bodies that would exhaust memory or the stack.

    A body without a Content-Length is read as empty by Django, so the header is
    enough to bound what is read.
    """

    def parse(self, stream, media_type=None, parser_context=None):
        if int(parser_context["request"].META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES:
            raise PayloadTooLarge
        try:
            return super().parse(stream, media_type, parser_context)
        except RecursionError as exc:
            raise ParseError("JSON is nested too deeply") from exc

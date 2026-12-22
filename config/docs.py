from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema


def docs(summary, *, returns, status=200, body=None, sample=None, errors=None):
    """Describe one endpoint for Swagger. errors maps an HTTP status to its codes."""
    examples = [
        OpenApiExample("Response", value=returns, response_only=True, status_codes=[str(status)])
    ]
    if sample is not None:
        examples.append(OpenApiExample("Request", value=sample, request_only=True))
    responses = {status: OpenApiTypes.OBJECT}
    for code, names in (errors or {}).items():
        responses[code] = OpenApiResponse(OpenApiTypes.OBJECT, description=names)
    return extend_schema(summary=summary, request=body, responses=responses, examples=examples)

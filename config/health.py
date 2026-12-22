from django.db import Error, connection
from django.http import JsonResponse


def health_middleware(get_response):
    """Answer probes before host checks and HTTPS redirects.

    Load balancers probe by IP address over plain HTTP. /livez says the process
    runs (restart it if not); /healthz says it can also reach its database (stop
    sending it traffic if not).
    """

    def middleware(request):
        if request.path == "/livez":
            return JsonResponse({"status": "ok"})
        if request.path == "/healthz":
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
            except Error:
                return JsonResponse({"error": "unavailable"}, status=503)
            return JsonResponse({"status": "ok"})
        return get_response(request)

    return middleware

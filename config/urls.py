from django.db import connection
from django.urls import include, path
from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return Response({"status": "ok"})


urlpatterns = [
    path("healthz", healthz),
    path("api/", include("shop.urls")),
    path("api/", include("returns.urls")),
]
handler404 = "config.errors.not_found"
handler500 = "config.errors.server_error"

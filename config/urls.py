from django.conf import settings
from django.db import connection
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .docs import docs


@docs("Check that the app can reach its database", returns={"status": "ok"})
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
if settings.DEBUG:  # Swagger is for development; production serves the API only
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    ]
handler404 = "config.errors.not_found"
handler500 = "config.errors.server_error"

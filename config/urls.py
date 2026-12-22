from django.conf import settings
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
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

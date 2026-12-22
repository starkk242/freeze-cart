from django.conf import settings
from django.urls import path

from . import views

urlpatterns = [
    path("carts/", views.CartsView.as_view()),
    path("carts/<str:cart_id>/lines/", views.CartLinesView.as_view()),
    path("catalog/<str:sku>", views.CatalogView.as_view()),
    path("payments/begin/", views.BeginPaymentView.as_view()),
    path("payments/<str:attempt_id>/complete/", views.CompletePaymentView.as_view()),
]
if settings.EXPIRE_ENDPOINT:
    urlpatterns.append(path("payments/expire/", views.ExpireHoldsView.as_view()))

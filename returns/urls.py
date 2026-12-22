from django.urls import path

from . import views

urlpatterns = [
    path("models/active", views.ActiveModelView.as_view()),
    path("predictions/return-risk", views.ReturnRiskView.as_view()),
]

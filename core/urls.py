from django.urls import path

from core import views

app_name = "core"

urlpatterns = [
    path("inicio", views.inicio, name="inicio"),
]

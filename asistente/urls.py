from django.urls import path

from asistente import views

app_name = "asistente"

urlpatterns = [
    path("asistente/mensaje", views.mensaje, name="mensaje"),
]

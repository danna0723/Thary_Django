"""
Rutas del proyecto. Las URL conservan las del sistema Flask original.

El asistente (Ollama) solo se enruta si settings.ASISTENTE_HABILITADO, igual
que el blueprint comentado en Flask.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
    path("", include("usuarios.urls")),
    path("", include("predicciones.urls")),
    path("catalogo/", include("catalogo.urls")),
]

if settings.ASISTENTE_HABILITADO:
    urlpatterns.append(path("", include("asistente.urls")))

# django-ratelimit lanza Ratelimited (PermissionDenied): se responde 429.
handler403 = "core.views.limite_excedido"

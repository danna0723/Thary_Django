"""Variables disponibles en todas las plantillas (antes
inyectar_nombre_empresa de app/__init__.py en Flask)."""

from django.conf import settings

from core.services.empresa import cargar_nombre_empresa


def globales(request):
    usuario = getattr(request, "user", None)
    empresa = getattr(usuario, "empresa", None) if usuario is not None and usuario.is_authenticated else None
    return {
        "nombre_empresa": cargar_nombre_empresa(empresa),
        "ASISTENTE_HABILITADO": settings.ASISTENTE_HABILITADO,
    }

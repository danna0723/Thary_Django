"""Variables disponibles en todas las plantillas (antes
inyectar_nombre_empresa de app/__init__.py en Flask)."""

from django.conf import settings

from core.services.empresa import cargar_nombre_empresa


VISTAS_ANALISIS = {
    "predicciones:dashboard", "predicciones:inventario", "predicciones:presupuesto",
    "predicciones:calendario", "predicciones:pedido", "predicciones:pedido_confirmar",
    "predicciones:pedido_deshacer",
}
VISTAS_PANTALLAS = {
    "predicciones:desarrollo", "usuarios:usuarios_nuevo",
    "usuarios:actividad_empresa", "usuarios:perfil",
}


def globales(request):
    usuario = getattr(request, "user", None)
    empresa = getattr(usuario, "empresa", None) if usuario is not None and usuario.is_authenticated else None
    vista = ""
    match = getattr(request, "resolver_match", None)
    if match is not None:
        vista = match.view_name or ""

    # Resaltado del menú lateral (antes request.endpoint en Jinja2).
    analisis_activo = vista in VISTAS_ANALISIS
    if analisis_activo:
        seccion = "Análisis"
    elif vista in VISTAS_PANTALLAS:
        seccion = "Pantallas"
    else:
        seccion = "Inicio"

    return {
        "vista_actual": vista,
        "analisis_activo": analisis_activo,
        "seccion_actual": seccion,
        "es_admin": bool(getattr(usuario, "is_authenticated", False) and getattr(usuario, "es_admin", False)),
        "nombre_empresa": cargar_nombre_empresa(empresa),
        "ASISTENTE_HABILITADO": settings.ASISTENTE_HABILITADO,
    }

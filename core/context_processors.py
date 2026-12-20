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
# Catálogo de productos sanitarios: cualquier vista del namespace "catalogo".
PREFIJO_CATALOGO = "catalogo:"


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
    elif vista in VISTAS_PANTALLAS or vista.startswith(PREFIJO_CATALOGO):
        seccion = "Pantallas"
    else:
        seccion = "Inicio"

    return {
        "vista_actual": vista,
        "analisis_activo": analisis_activo,
        "seccion_actual": seccion,
        "es_admin": bool(getattr(usuario, "is_authenticated", False) and getattr(usuario, "es_admin", False)),
        "nombre_empresa": cargar_nombre_empresa(empresa),
        "dominio_empresa": getattr(empresa, "dominio", None),
        "es_salud": bool(empresa is not None and empresa.es_salud),
        "catalogo_activo": vista.startswith(PREFIJO_CATALOGO),
        "ASISTENTE_HABILITADO": settings.ASISTENTE_HABILITADO,
    }

"""
Bitácora de movimientos (antes app/services/actividad.py de Flask): quién
hizo qué y cuándo dentro de una empresa. Se usa en "Mi perfil" (cada
usuario ve lo suyo) y en "Actividad de la empresa" (solo el admin).
"""

from django.utils import timezone

from core.models import Actividad

_CAMPOS = ("id", "empresa_id", "username", "nombre_usuario", "tipo", "descripcion", "fecha")


def registrar(empresa, username, nombre_usuario, tipo, descripcion):
    """Agrega una fila a la bitácora. Se llama justo después de que la
    acción salió bien; si la acción falla, no queda registrada."""
    Actividad.objects.create(
        empresa_id=getattr(empresa, "pk", empresa),
        username=username,
        nombre_usuario=nombre_usuario,
        tipo=tipo,
        descripcion=descripcion,
    )


def nombre_usuario(request):
    """Nombre visible de quien hace la petición (nombre o, si no tiene,
    username), el mismo que se guarda en la bitácora y en los pedidos."""
    return request.user.nombre or request.user.username


def registrar_desde_request(request, tipo, descripcion, empresa=None):
    """registrar() con los datos del usuario logueado. La empresa es
    request.empresa (fijada por los decoradores de core/permisos.py) salvo
    que se indique otra."""
    registrar(
        empresa if empresa is not None else request.empresa,
        request.user.username,
        nombre_usuario(request),
        tipo,
        descripcion,
    )


def _con_fecha_legible(filas):
    resultado = []
    for fila in filas:
        if fila.get("fecha"):
            fila["fecha"] = timezone.localtime(fila["fecha"]).strftime("%d/%m/%Y %H:%M")
        resultado.append(fila)
    return resultado


def listar_propia(empresa, username, limite=200):
    """Movimientos de un solo usuario (pantalla "Mi perfil")."""
    filas = Actividad.objects.de_empresa(empresa).filter(username=username).values(*_CAMPOS)[:limite]
    return _con_fecha_legible(list(filas))


def listar_empresa(empresa, limite=300):
    """Movimientos de todos los usuarios de una empresa (solo admin)."""
    filas = Actividad.objects.de_empresa(empresa).values(*_CAMPOS)[:limite]
    return _con_fecha_legible(list(filas))

"""
Acceso a las vistas: sesión, empresa del usuario, rol y dominio.

Única fuente de los decoradores de permisos del proyecto. Cada decorador es
autosuficiente: verifica la sesión por sí mismo (login_required) y no
depende del orden en que se apile con otros.

  @empresa_requerida  sesión + empresa. Fija request.empresa; una cuenta sin
                      empresa (p. ej. un superusuario de /admin/) recibe 404.
  @admin_required     lo anterior + rol "admin" de negocio. Un empleado es
                      enviado al dashboard con un aviso (como en Flask).
  @solo_salud         lo de @empresa_requerida + empresa del dominio salud.

La empresa sale SIEMPRE de la sesión (request.user.empresa), nunca de un
parámetro del cliente: ese es el aislamiento multiempresa.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme

MENSAJE_SIN_EMPRESA = "Tu cuenta no pertenece a ninguna empresa."


def empresa_de(request):
    """Empresa del usuario logueado, o None (anónimo o cuenta sin empresa).
    Para las pocas vistas que funcionan también sin empresa (inicio,
    perfil); el resto usa @empresa_requerida y request.empresa."""
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return None
    return usuario.empresa


def _fijar_empresa(request):
    """Fija request.empresa o lanza 404 si la cuenta no tiene empresa."""
    empresa = empresa_de(request)
    if empresa is None:
        raise Http404(MENSAJE_SIN_EMPRESA)
    request.empresa = empresa
    return empresa


def empresa_requerida(vista):
    """Exige sesión y una empresa asociada a la cuenta; fija request.empresa."""

    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        _fijar_empresa(request)
        return vista(request, *args, **kwargs)

    return envoltura


def admin_required(vista):
    """Exige sesión, rol "admin" y empresa; fija request.empresa. Un empleado
    que intente entrar es enviado al dashboard con un aviso, como en Flask.

    Toda pantalla de administrador trabaja sobre los datos de su empresa: así
    un admin sin empresa recibe 404 en vez de, por ejemplo, crear cuentas
    con empresa=None (que en crear_usuario crearía una empresa nueva)."""

    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not request.user.es_admin:
            messages.info(request, "Esa sección es solo para el administrador.")
            return redirect("predicciones:dashboard")
        _fijar_empresa(request)
        return vista(request, *args, **kwargs)

    return envoltura


def solo_salud(vista):
    """Exige sesión, empresa y que la empresa sea del dominio salud (catálogo
    de productos sanitarios); fija request.empresa. Si la empresa es de otro
    sector, avisa y redirige a la pantalla de inicio de su rol."""

    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not _fijar_empresa(request).es_salud:
            messages.info(request, "El catálogo de productos sanitarios está disponible para empresas del sector Salud.")
            return redirect("predicciones:index" if request.user.es_admin else "predicciones:dashboard")
        return vista(request, *args, **kwargs)

    return envoltura


def url_siguiente(request):
    """URL de regreso indicada por el cliente ("next"; "siguiente" se acepta
    por compatibilidad), solo si es una ruta de este mismo sitio. Si no hay
    o es externa, devuelve "" (así se evitan redirecciones abiertas)."""
    siguiente = (
        request.POST.get("next") or request.GET.get("next")
        or request.POST.get("siguiente") or request.GET.get("siguiente") or ""
    )
    if siguiente and url_has_allowed_host_and_scheme(
        siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return siguiente
    return ""

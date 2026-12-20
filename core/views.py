from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django_ratelimit.exceptions import Ratelimited

from core.permisos import empresa_de
from predicciones.services.persistencia import cargar_ultima_corrida


@login_required
def inicio(request):
    """Menú de tarjetas con todas las opciones, filtradas por rol. Recibe el
    último resultado (si existe) solo para resaltar la tarjeta de Pedido
    cuando hay productos en alerta. Es la pantalla a la que lleva el login,
    así que una cuenta sin empresa (superusuario de /admin/) la ve sin datos
    en vez de un 404."""
    empresa = empresa_de(request)
    resultado = cargar_ultima_corrida(empresa) if empresa else None
    return render(request, "core/inicio.html", {"r": resultado})


def limite_excedido(request, exception=None):
    """handler403: django-ratelimit lanza Ratelimited (subclase de
    PermissionDenied) al pasar el límite; se responde 429 como flask-limiter.
    Cualquier otro 403 se mantiene como 403."""
    if isinstance(exception, Ratelimited):
        respuesta = render(request, "429.html", status=429)
        respuesta["Retry-After"] = "60"
        return respuesta
    return HttpResponseForbidden("Acceso denegado.")

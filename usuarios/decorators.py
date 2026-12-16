"""
Decoradores de acceso (antes login_required / admin_required de
app/services/auth.py en Flask).

login_required es el de Django (django.contrib.auth.decorators) y redirige a
settings.LOGIN_URL. admin_required además exige rol "admin" de negocio.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def admin_required(vista):
    """Como login_required, pero exige rol "admin". Un empleado que intente
    entrar es enviado al dashboard con un aviso, como en Flask."""

    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not request.user.es_admin:
            messages.info(request, "Esa sección es solo para el administrador.")
            return redirect("predicciones:dashboard")
        return vista(request, *args, **kwargs)

    return envoltura

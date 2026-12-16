"""
Autenticación y cuentas (antes app/routes/auth.py y las pantallas de perfil
y actividad de app/routes/main.py en Flask).
"""

from django.contrib import messages
from django.contrib.auth import authenticate, login as iniciar_sesion, logout as cerrar_sesion
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django_ratelimit import ALL
from django_ratelimit.decorators import ratelimit

from core.services.actividad import listar_empresa, listar_propia, registrar as registrar_actividad
from core.services.empresa import guardar_nombre_empresa
from usuarios.decorators import admin_required
from usuarios.services import buscar_usuario, crear_usuario, listar_usuarios


def _destino_seguro(request):
    siguiente = request.POST.get("next") or request.GET.get("next") or ""
    if siguiente and url_has_allowed_host_and_scheme(
        siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return siguiente
    return None


# Puertas de entrada públicas: 10 intentos por minuto por IP (igual que
# flask-limiter) corta fuerza bruta y spam de registros sin molestar a quien
# se equivoca de contraseña un par de veces.
@ratelimit(key="ip", rate="10/m", method=ALL, block=True)
def login(request):
    if request.user.is_authenticated:
        return redirect("core:inicio")

    if request.method == "POST":
        identificador = request.POST.get("identificador", "").strip()
        password = request.POST.get("password", "")

        usuario = authenticate(request, username=identificador, password=password)
        if usuario is None:
            messages.error(request, "Usuario o contraseña incorrectos.")
            return redirect("usuarios:login")

        iniciar_sesion(request, usuario)
        # Tanto admin como empleado arrancan en el menú de inicio.
        return redirect(_destino_seguro(request) or "core:inicio")

    return render(request, "usuarios/login.html", {"next": request.GET.get("next", "")})


@ratelimit(key="ip", rate="10/m", method=ALL, block=True)
def registro(request):
    """Registro público: siempre crea un admin con una empresa nueva y
    propia. Los empleados los crea cada admin desde usuarios_nuevo."""
    if request.method == "POST":
        nombre_empresa = request.POST.get("nombre_empresa", "").strip()
        if not nombre_empresa:
            messages.error(request, "Ingresa el nombre de la empresa.")
            return redirect("usuarios:registro")

        usuario, error = crear_usuario(
            request.POST.get("nombre", ""),
            request.POST.get("username", ""),
            request.POST.get("email", ""),
            request.POST.get("password", ""),
            rol="admin",
        )
        if error:
            messages.error(request, error)
            return redirect("usuarios:registro")

        guardar_nombre_empresa(usuario.empresa, nombre_empresa)
        iniciar_sesion(request, usuario)
        messages.success(request, f"Cuenta de administrador creada. ¡Bienvenido/a, {usuario.nombre}!")
        return redirect("core:inicio")

    return render(request, "usuarios/registro.html")


@admin_required
def usuarios_nuevo(request):
    """El admin crea cuentas (empleado u otro admin) dentro de SU empresa:
    la empresa sale de la sesión, nunca del formulario."""
    empresa = request.user.empresa
    if request.method == "POST":
        usuario, error = crear_usuario(
            request.POST.get("nombre", ""),
            request.POST.get("username", ""),
            request.POST.get("email", ""),
            request.POST.get("password", ""),
            rol=request.POST.get("rol", "empleado"),
            empresa=empresa,
        )
        if error:
            messages.error(request, error)
        else:
            messages.success(request, f"Cuenta creada para {usuario.nombre} ({usuario.rol}).")
            registrar_actividad(
                empresa, request.user.username, request.user.nombre or request.user.username,
                "usuario_creado", f"Creó la cuenta de {usuario.nombre} (rol: {usuario.rol}).",
            )
        return redirect("usuarios:usuarios_nuevo")

    return render(request, "usuarios/usuarios.html", {"usuarios": listar_usuarios(empresa)})


@require_POST
def logout(request):
    cerrar_sesion(request)
    messages.info(request, "Sesión cerrada.")
    return redirect("usuarios:login")


@login_required
def perfil(request):
    """Datos de la cuenta y los movimientos que este usuario hizo."""
    movimientos = listar_propia(request.user.empresa, request.user.username)
    return render(
        request, "usuarios/perfil.html",
        {"movimientos": movimientos, "usuario": buscar_usuario(request.user.username)},
    )


@admin_required
def actividad_empresa(request):
    """Bitácora de todos los usuarios de la empresa del admin."""
    return render(request, "usuarios/actividad.html", {"movimientos": listar_empresa(request.user.empresa)})

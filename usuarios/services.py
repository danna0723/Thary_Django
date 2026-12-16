"""
Servicios de cuentas de usuario (antes app/services/auth.py de Flask,
con SQL crudo sobre la tabla "usuarios"). Mismas reglas y mismos
mensajes de error; el acceso a datos pasa por el ORM.

Los decoradores login_required / admin_required de Flask se reemplazan
en la fase 3 (django.contrib.auth y usuarios/decorators.py).
"""

from django.db import IntegrityError, transaction

from core.models import Empresa
from usuarios.models import Usuario


def _usuario_a_dict(usuario):
    """Formato plano equivalente al dict que devolvía Flask, sin el hash de
    la contraseña (no hace falta ni conviene exponerlo)."""
    if usuario is None:
        return None
    return {
        "id": usuario.id,
        "nombre": usuario.nombre,
        "username": usuario.username,
        "email": usuario.email,
        "rol": usuario.rol,
        "empresa_id": usuario.empresa_id,
    }


def buscar_usuario_obj(username_o_email):
    """Busca por nombre de usuario y, si no hay, por email (sin importar
    mayúsculas). Devuelve la instancia de Usuario o None."""
    valor = (username_o_email or "").strip()
    if not valor:
        return None
    usuario = Usuario.objects.filter(username__iexact=valor).first()
    if usuario is None:
        usuario = Usuario.objects.filter(email__iexact=valor).first()
    return usuario


def buscar_usuario(username):
    username = (username or "").strip()
    return _usuario_a_dict(Usuario.objects.filter(username__iexact=username).first())


def buscar_por_email(email):
    email = (email or "").strip()
    return _usuario_a_dict(Usuario.objects.filter(email__iexact=email).first())


def listar_usuarios(empresa):
    """Cuentas de UNA empresa (cada admin ve solo a su gente), en orden de
    creación, sin el hash de la contraseña."""
    return list(
        Usuario.objects.filter(empresa=empresa)
        .order_by("id")
        .values("nombre", "username", "email", "rol")
    )


def crear_usuario(nombre, username, email, password, rol=Usuario.EMPLEADO, empresa=None):
    """
    Devuelve (usuario, error). error es None si todo salió bien; usuario es
    la instancia de Usuario creada.

    empresa: a qué empresa pertenece la cuenta (instancia o id). Si no se
    pasa (registro público, que siempre crea un admin), se crea una
    empresa nueva en la misma transacción: cada admin que se registra
    arranca su propio inventario. Al crear un empleado desde la pantalla
    de usuarios, se pasa la empresa del admin que lo crea.
    """
    nombre = (nombre or "").strip()
    username = (username or "").strip()
    email = (email or "").strip()
    password = password or ""

    if not nombre or not username or not email or not password:
        return None, "Todos los campos son obligatorios."
    if len(password) < 6:
        return None, "La contraseña debe tener al menos 6 caracteres."
    if rol not in (Usuario.ADMIN, Usuario.EMPLEADO):
        rol = Usuario.EMPLEADO
    if Usuario.objects.filter(username__iexact=username).exists():
        return None, "Ese nombre de usuario ya está en uso."
    if Usuario.objects.filter(email__iexact=email).exists():
        return None, "Ese email ya está registrado."

    try:
        with transaction.atomic():
            if empresa is None:
                empresa = Empresa.objects.create()
            elif not isinstance(empresa, Empresa):
                empresa = Empresa.objects.get(pk=empresa)
            usuario = Usuario(
                nombre=nombre, username=username, email=email, rol=rol, empresa=empresa,
            )
            usuario.set_password(password)
            usuario.save()
    except IntegrityError:
        # Dos registros simultáneos con el mismo usuario/email: la
        # restricción única de la base de datos gana.
        return None, "Ese nombre de usuario o email ya está registrado."

    return usuario, None


def verificar_credenciales(username_o_email, password):
    """Permite iniciar sesión con nombre de usuario o email. Devuelve la
    instancia de Usuario o None."""
    usuario = buscar_usuario_obj(username_o_email)
    if usuario is None or not usuario.check_password(password or ""):
        return None
    return usuario

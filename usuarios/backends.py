from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class UsernameOEmailBackend(ModelBackend):
    """Permite iniciar sesión con nombre de usuario o email indistintamente,
    sin importar mayúsculas (verificar_credenciales en Flask)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        if not username or password is None:
            return None

        from usuarios.services import buscar_usuario_obj

        usuario = buscar_usuario_obj(username)
        if usuario is None:
            # Igual que ModelBackend: se calcula un hash igualmente para que
            # el tiempo de respuesta no revele si la cuenta existe.
            get_user_model()().set_password(password)
            return None
        if usuario.check_password(password) and self.user_can_authenticate(usuario):
            return usuario
        return None

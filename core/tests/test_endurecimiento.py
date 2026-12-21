"""
Pruebas del bloque de endurecimiento:

- SubidaCSVForm (predicciones/forms.py): archivo obligatorio, extensión .csv,
  máximo settings.MAX_UPLOAD_MB; presupuesto/horizonte inválidos quedan en
  None sin bloquear la subida.
- Contraseñas: crear_usuario aplica validate_password con los
  AUTH_PASSWORD_VALIDATORS de config/settings.py (registro y usuarios_nuevo).
- Límite de tasa: /procesar, /catalogo/recalcular/ y /asistente/mensaje
  responden 429 con Retry-After al pasarse, contando por usuario.
- config/settings.py: DEBUG es False por defecto y entonces activa los
  ajustes HTTPS de producción y el correo SMTP; una variable del entorno manda
  sobre el .env (load_dotenv con override=False).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import include, path, reverse

from conftest import PASSWORD, cliente_de
from config.urls import urlpatterns as urlpatterns_proyecto
from core.models import Empresa
from predicciones.forms import MENSAJE_EXTENSION, MENSAJE_SIN_ARCHIVO, SubidaCSVForm
from usuarios.models import Usuario
from usuarios.services import crear_usuario

RAIZ = Path(__file__).resolve().parents[2]
MB = 1024 * 1024

# Rutas del proyecto + el asistente (en las pruebas ASISTENTE_HABILITADO es
# False y config/urls.py no lo enruta). Las usan las pruebas marcadas con
# @pytest.mark.urls(__name__).
urlpatterns = [*urlpatterns_proyecto, path("", include("asistente.urls"))]
handler403 = "core.views.limite_excedido"


def _mensajes(respuesta):
    return [str(m) for m in get_messages(respuesta.wsgi_request)]


def _csv(nombre="ventas.csv", contenido=b"a,b\n1,2\n"):
    return SimpleUploadedFile(nombre, contenido, content_type="text/csv")


def _form(archivo=None, **datos):
    archivos = {"archivo": archivo} if archivo is not None else {}
    return SubidaCSVForm(datos, archivos)


# --- SubidaCSVForm ---------------------------------------------------------------

def test_form_sin_archivo():
    form = _form()
    assert not form.is_valid()
    assert form.primer_error() == MENSAJE_SIN_ARCHIVO


@pytest.mark.parametrize("nombre", ["ventas.xlsx", "ventas.csv.exe", "ventas", "csv", "ventas.txt"])
def test_form_rechaza_extension_invalida(nombre):
    form = _form(_csv(nombre))
    assert not form.is_valid()
    assert form.primer_error() == MENSAJE_EXTENSION


@pytest.mark.parametrize("nombre", ["ventas.csv", "VENTAS.CSV", "mis.ventas.Csv"])
def test_form_acepta_csv_sin_importar_mayusculas(nombre):
    assert _form(_csv(nombre)).is_valid()


def test_form_rechaza_archivo_mayor_a_10_mb(settings):
    assert settings.MAX_UPLOAD_MB == 10
    form = _form(_csv(contenido=b"x" * (10 * MB + 1)))
    assert not form.is_valid()
    assert form.primer_error() == "El archivo supera el límite de 10 MB. Sube un CSV más pequeño."


def test_form_acepta_exactamente_10_mb():
    assert _form(_csv(contenido=b"x" * (10 * MB))).is_valid()


def test_form_lee_el_limite_al_validar(settings):
    """El límite no se congela al importar: la prueba existente de
    test_vistas_fase3 lo baja a 0 con la fixture settings."""
    settings.MAX_UPLOAD_MB = 0
    assert not _form(_csv()).is_valid()


def test_form_csv_vacio_no_se_rechaza_aqui():
    """Igual que antes del formulario: el CSV vacío lo rechaza el pipeline."""
    assert _form(_csv(contenido=b"")).is_valid()


@pytest.mark.parametrize("texto, esperado", [
    ("", None), ("   ", None), ("abc", None), ("0", None), ("-5", None),
    ("1500", 1500.0), (" 2500.5 ", 2500.5),
])
def test_form_presupuesto(texto, esperado):
    form = _form(_csv(), presupuesto=texto)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["presupuesto"] == esperado


@pytest.mark.parametrize("texto, esperado", [
    ("", None), ("x", None), ("3.5", None), ("6", 6), (" 12 ", 12),
])
def test_form_horizonte(texto, esperado):
    form = _form(_csv(), horizonte_meses=texto)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["horizonte_meses"] == esperado


def test_procesar_muestra_el_mensaje_del_formulario(admin_a):
    r = cliente_de(admin_a).post(reverse("predicciones:procesar"), {"archivo": _csv("ventas.xlsx")})
    assert r.status_code == 302 and r["Location"] == reverse("predicciones:index")
    assert _mensajes(r) == [MENSAJE_EXTENSION]


def test_procesar_pasa_presupuesto_y_horizonte_limpios(admin_a, media_tmp, monkeypatch):
    recibidos = {}

    def falso_flujo(empresa, ruta_csv, presupuesto, horizonte_meses):
        recibidos.update(presupuesto=presupuesto, horizonte=horizonte_meses)
        raise ValueError("alto aquí")

    monkeypatch.setattr("predicciones.views.ejecutar_flujo", falso_flujo)
    cliente_de(admin_a).post(
        reverse("predicciones:procesar"),
        {"archivo": _csv(), "presupuesto": "-3", "horizonte_meses": "4"},
    )
    assert recibidos == {"presupuesto": None, "horizonte": 4}


# --- Contraseñas (validate_password) ------------------------------------------

@pytest.mark.parametrize("password, fragmento", [
    ("abc12", "8"),            # demasiado corta
    ("48291736", "numérica"),  # solo números
    ("password", "común"),     # contraseña común
    ("carolina99", "parecida"),  # se parece al nombre de usuario
])
def test_crear_usuario_rechaza_contrasenas_debiles(db, password, fragmento):
    usuario, error = crear_usuario("Carolina", "carolina99", "caro@x.co", password, rol="admin")
    assert usuario is None
    assert fragmento in error.lower()
    assert not Usuario.objects.filter(username="carolina99").exists()
    assert not Empresa.objects.exists()


def test_crear_usuario_acepta_contrasena_valida(db):
    usuario, error = crear_usuario("Carolina", "carolina99", "caro@x.co", PASSWORD, rol="admin")
    assert error is None and usuario.check_password(PASSWORD)


def test_registro_con_contrasena_debil_no_crea_la_cuenta(db):
    r = cliente_de_anonimo().post(reverse("usuarios:registro"), {
        "nombre_empresa": "Clínica", "nombre": "Carolina", "username": "carolina99",
        "email": "caro@x.co", "password": "123456",
    })
    assert r.status_code == 302 and r["Location"] == reverse("usuarios:registro")
    assert not Usuario.objects.exists() and not Empresa.objects.exists()
    assert any("8" in m for m in _mensajes(r))


def test_usuarios_nuevo_con_contrasena_debil_no_crea_la_cuenta(admin_a):
    r = cliente_de(admin_a).post(reverse("usuarios:usuarios_nuevo"), {
        "nombre": "Nuevo", "username": "nuevo", "email": "nuevo@x.co", "password": "corta", "rol": "empleado",
    })
    assert r.status_code == 302
    assert not Usuario.objects.filter(username="nuevo").exists()


def cliente_de_anonimo():
    from django.test import Client

    return Client()


# --- Límite de tasa (429) ---------------------------------------------------------

def _assert_429(respuesta):
    assert respuesta.status_code == 429
    assert respuesta["Retry-After"] == "60"


def test_procesar_limita_a_5_por_minuto(admin_a, empresa_b, admin_b):
    c = cliente_de(admin_a)
    url = reverse("predicciones:procesar")
    # Sin archivo: el formulario corta enseguida, pero el intento cuenta igual.
    assert [c.post(url).status_code for _ in range(5)] == [302] * 5
    _assert_429(c.post(url))
    # El límite es por usuario: otro admin no queda bloqueado.
    assert cliente_de(admin_b).post(url).status_code == 302


def test_procesar_get_no_consume_el_cupo(admin_a):
    c = cliente_de(admin_a)
    url = reverse("predicciones:procesar")
    assert all(c.get(url).status_code == 405 for _ in range(6))
    assert c.post(url).status_code == 302


def test_procesar_anonimo_va_al_login_sin_contar(db):
    c = cliente_de_anonimo()
    url = reverse("predicciones:procesar")
    codigos = {c.post(url).status_code for _ in range(7)}
    assert codigos == {302}


def test_recalcular_limita_a_5_por_minuto(admin_a):
    empresa = admin_a.empresa
    empresa.dominio = Empresa.SALUD
    empresa.save()
    c = cliente_de(admin_a)
    url = reverse("catalogo:recalcular")
    # Sin corrida previa la vista redirige con un aviso; el intento cuenta.
    assert [c.post(url).status_code for _ in range(5)] == [302] * 5
    _assert_429(c.post(url))


@pytest.mark.urls(__name__)
def test_asistente_limita_a_20_por_minuto(admin_a, monkeypatch):
    monkeypatch.setattr("asistente.views.preguntar_asistente", lambda texto, historial: "ok")
    c = cliente_de(admin_a)
    url = reverse("asistente:mensaje")
    cuerpo = json.dumps({"mensaje": "¿Cuánto pido?"})
    codigos = [c.post(url, cuerpo, content_type="application/json").status_code for _ in range(20)]
    assert codigos == [200] * 20
    _assert_429(c.post(url, cuerpo, content_type="application/json"))


# --- config/settings.py en modo producción ------------------------------------

def _settings_con(**entorno):
    """Importa config.settings en un proceso aparte con estas variables (las
    del entorno mandan sobre el .env local) y devuelve los valores que
    interesan."""
    codigo = (
        "import json, config.settings as s;"
        "m = s.MAILERS['default'];"
        "print(json.dumps({"
        "'DEBUG': s.DEBUG,"
        "'SSL_REDIRECT': getattr(s, 'SECURE_SSL_REDIRECT', False),"
        "'PROXY': getattr(s, 'SECURE_PROXY_SSL_HEADER', None),"
        "'SESSION_SECURE': getattr(s, 'SESSION_COOKIE_SECURE', False),"
        "'CSRF_SECURE': getattr(s, 'CSRF_COOKIE_SECURE', False),"
        "'HSTS': getattr(s, 'SECURE_HSTS_SECONDS', 0),"
        "'MAIL_BACKEND': m['BACKEND'],"
        "'MAIL_OPTIONS': m.get('OPTIONS', {}),"
        "}))"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "EMAIL_"))}
    env.pop("SECRET_KEY", None)
    env.update(entorno)
    salida = subprocess.run(
        [sys.executable, "-c", codigo], cwd=RAIZ, env=env, capture_output=True, text=True, check=True,
    )
    return json.loads(salida.stdout.strip().splitlines()[-1])


def test_settings_produccion_activa_https_y_smtp():
    valores = _settings_con(
        DJANGO_DEBUG="False", SECRET_KEY="x" * 60,
        EMAIL_HOST="smtp.ejemplo.com", EMAIL_PORT="2525", EMAIL_HOST_USER="u", EMAIL_HOST_PASSWORD="p",
    )
    assert valores["DEBUG"] is False
    assert valores["SSL_REDIRECT"] is True
    assert valores["PROXY"] == ["HTTP_X_FORWARDED_PROTO", "https"]
    assert valores["SESSION_SECURE"] is True and valores["CSRF_SECURE"] is True
    assert valores["HSTS"] == 3600
    assert valores["MAIL_BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert valores["MAIL_OPTIONS"]["host"] == "smtp.ejemplo.com"
    assert valores["MAIL_OPTIONS"]["port"] == 2525
    assert valores["MAIL_OPTIONS"]["username"] == "u"


def test_settings_produccion_sin_https_para_pruebas_locales():
    valores = _settings_con(
        DJANGO_DEBUG="False", SECRET_KEY="x" * 60,
        DJANGO_SECURE_SSL_REDIRECT="False", DJANGO_COOKIES_SEGURAS="False", DJANGO_SECURE_HSTS_SECONDS="",
    )
    assert valores["SSL_REDIRECT"] is False
    assert valores["SESSION_SECURE"] is False and valores["CSRF_SECURE"] is False
    assert valores["HSTS"] == 3600  # vacío -> valor por defecto, no un error


def test_settings_desarrollo_no_activa_https():
    valores = _settings_con(DJANGO_DEBUG="True")
    assert valores["DEBUG"] is True
    assert valores["SSL_REDIRECT"] is False and valores["SESSION_SECURE"] is False
    assert valores["MAIL_BACKEND"] == "django.core.mail.backends.console.EmailBackend"


def test_settings_test_no_redirige_ni_usa_cookies_seguras(settings):
    """config/settings_test.py apaga los ajustes HTTPS haya o no .env."""
    assert settings.SECURE_SSL_REDIRECT is False
    assert settings.SESSION_COOKIE_SECURE is False
    assert settings.CSRF_COOKIE_SECURE is False
    assert settings.SECURE_HSTS_SECONDS == 0
    assert settings.SECURE_PROXY_SSL_HEADER is None

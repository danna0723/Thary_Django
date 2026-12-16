"""
Pruebas de seguridad transversales de la migración a Django:

- CSRF: todo POST sin token se rechaza con 403 (Flask no tenía CSRF).
- @admin_required: un empleado es enviado al dashboard.
- descargar / imagenes: path traversal ("../") devuelve 404.
- /asistente/mensaje no existe (404) con ASISTENTE_HABILITADO=False.
- /procesar rechaza archivos mayores a 10 MB (MAX_UPLOAD_MB).
"""

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from conftest import cliente_de
from predicciones.services.almacenamiento import carpeta_resultados, carpeta_uploads
from predicciones.models import Ejecucion

pytestmark = pytest.mark.django_db


# --- CSRF -----------------------------------------------------------------

def _cliente_csrf(usuario=None):
    c = Client(enforce_csrf_checks=True)
    if usuario is not None:
        c.force_login(usuario)
    return c


@pytest.mark.parametrize("ruta,datos", [
    ("/login", {"identificador": "ana", "password": "secreto1"}),
    ("/registro", {"nombre": "X", "nombre_empresa": "X", "username": "x", "email": "x@x.co",
                   "password": "secreto1"}),
])
def test_post_publico_sin_token_es_403(admin_a, ruta, datos):
    respuesta = _cliente_csrf().post(ruta, datos)
    assert respuesta.status_code == 403


def test_login_sin_token_no_inicia_sesion(admin_a):
    c = _cliente_csrf()
    c.post("/login", {"identificador": "ana", "password": "secreto1"})
    assert "_auth_user_id" not in c.session


@pytest.mark.parametrize("ruta,datos", [
    ("/logout", {}),
    ("/procesar", {"archivo": SimpleUploadedFile("d.csv", b"a,b\n1,2\n")}),
    ("/usuarios/nuevo", {"nombre": "N", "username": "n", "email": "n@x.co", "password": "secreto1"}),
    ("/pedido/confirmar", {"confirmar": "P1"}),
    ("/pedido/deshacer/P1", {}),
])
def test_post_autenticado_sin_token_es_403(admin_a, ruta, datos):
    assert _cliente_csrf(admin_a).post(ruta, datos).status_code == 403


def test_post_sin_token_no_cambia_nada(admin_a):
    from usuarios.models import Usuario

    _cliente_csrf(admin_a).post("/usuarios/nuevo", {
        "nombre": "N", "username": "n", "email": "n@x.co", "password": "secreto1",
    })
    assert not Usuario.objects.filter(username="n").exists()
    c = _cliente_csrf(admin_a)
    c.post("/logout")
    assert "_auth_user_id" in c.session


def test_post_con_token_valido_si_pasa(admin_a):
    """Control: el 403 de arriba se debe a la falta de token, no a otra cosa."""
    c = _cliente_csrf(admin_a)
    c.get("/inicio")  # el formulario de cerrar sesión entrega el token
    token = c.cookies["csrftoken"].value
    assert c.post("/logout", {"csrfmiddlewaretoken": token}).status_code == 302


def test_el_403_de_csrf_no_se_confunde_con_el_429():
    """handler403 traduce Ratelimited a 429; un fallo de CSRF sigue siendo 403."""
    respuesta = _cliente_csrf().post("/login", {"identificador": "x", "password": "y"})
    assert respuesta.status_code == 403
    assert "Retry-After" not in respuesta


def test_fetch_del_frontend_envia_el_token():
    """El JavaScript que hace POST con fetch manda la cabecera X-CSRFToken."""
    from pathlib import Path

    js = [p.read_text(encoding="utf-8") for p in (Path(settings.BASE_DIR) / "static" / "js").glob("*.js")]
    con_fetch = [t for t in js if "fetch(" in t and "POST" in t]
    assert con_fetch, "Se esperaba al menos un fetch POST (asistente.js)"
    assert all("X-CSRFToken" in t for t in con_fetch)


# --- @admin_required -------------------------------------------------------

@pytest.mark.parametrize("ruta", ["/", "/desarrollo", "/usuarios/nuevo", "/actividad",
                                  "/descargar/predicciones.csv", "/imagenes/grafica.png"])
def test_admin_required_envia_al_empleado_al_dashboard(empleado_a, ruta):
    respuesta = cliente_de(empleado_a).get(ruta)
    assert respuesta.status_code == 302
    assert respuesta["Location"] == "/dashboard"


def test_admin_required_avisa_al_empleado(empleado_a):
    respuesta = cliente_de(empleado_a).get("/desarrollo", follow=True)
    assert "Esa sección es solo para el administrador." in respuesta.content.decode()


def test_empleado_no_puede_procesar_por_post(empleado_a, media_tmp):
    c = cliente_de(empleado_a)
    respuesta = c.post("/procesar", {"archivo": SimpleUploadedFile("d.csv", b"a,b\n1,2\n")})
    assert respuesta.status_code == 302 and respuesta["Location"] == "/dashboard"
    assert not any(carpeta_uploads(empleado_a.empresa).iterdir())


def test_admin_required_sin_sesion_va_al_login(db):
    respuesta = Client().get("/desarrollo")
    assert respuesta.status_code == 302
    assert respuesta["Location"].startswith("/login")


def test_admin_si_entra(admin_a):
    assert cliente_de(admin_a).get("/").status_code == 200


# --- Path traversal --------------------------------------------------------

TRAVERSAL = [
    "..%2Fsecreto.txt",
    "..%2F..%2Fsecreto.txt",
    "..%5Csecreto.txt",
    "%2E%2E%2Fsecreto.txt",
    "..%2F..%2F..%2Fdb.sqlite3",
    "..%2F..%2F..%2Fconfig%2Fsettings.py",
    "%2Fetc%2Fpasswd",
    "C:%5CWindows%5Cwin.ini",
    "..",
]


@pytest.fixture
def secreto_fuera(admin_a, media_tmp):
    """Un archivo justo fuera de la carpeta de resultados de la empresa."""
    carpeta = carpeta_resultados(admin_a.empresa)
    (carpeta.parent / "secreto.txt").write_text("no debería salir", encoding="utf-8")
    (carpeta / "propio.csv").write_text("a,b\n", encoding="utf-8")
    return carpeta


@pytest.mark.parametrize("vista", ["descargar", "imagenes"])
@pytest.mark.parametrize("nombre", TRAVERSAL)
def test_path_traversal_es_404(admin_a, secreto_fuera, vista, nombre):
    respuesta = cliente_de(admin_a).get(f"/{vista}/{nombre}")
    assert respuesta.status_code == 404
    assert b"no deber" not in respuesta.content


@pytest.mark.parametrize("vista", ["descargar", "imagenes"])
def test_archivo_propio_si_se_sirve(admin_a, secreto_fuera, vista):
    """Control: el 404 de arriba no es porque la vista nunca sirva nada."""
    assert cliente_de(admin_a).get(f"/{vista}/propio.csv").status_code == 200


# --- Asistente ------------------------------------------------------------

def test_asistente_apagado_por_defecto():
    assert settings.ASISTENTE_HABILITADO is False


def test_asistente_mensaje_es_404_si_esta_deshabilitado(admin_a):
    respuesta = cliente_de(admin_a).post(
        "/asistente/mensaje", {"mensaje": "hola"}, content_type="application/json",
    )
    assert respuesta.status_code == 404


def test_asistente_no_tiene_ruta_con_nombre(admin_a):
    from django.urls import NoReverseMatch, reverse

    with pytest.raises(NoReverseMatch):
        reverse("asistente:mensaje")


# --- Tamaño máximo del CSV ---------------------------------------------------

def test_limite_de_subida_es_10_mb():
    assert settings.MAX_UPLOAD_MB == 10


def test_procesar_rechaza_csv_mayor_a_10_mb(admin_a, media_tmp):
    grande = b"Fecha,Producto,Demanda\n" + b"2026-01-01,P1,1\n" * ((10 * 1024 * 1024) // 16 + 1)
    assert len(grande) > 10 * 1024 * 1024

    respuesta = cliente_de(admin_a).post(
        "/procesar", {"archivo": SimpleUploadedFile("grande.csv", grande, content_type="text/csv")}, follow=True,
    )
    assert respuesta.redirect_chain[0] == ("/", 302)
    assert "supera el límite de 10 MB" in respuesta.content.decode()
    # No se guardó el archivo ni se corrió el pipeline.
    assert not any(carpeta_uploads(admin_a.empresa).iterdir())
    assert not Ejecucion.objects.de_empresa(admin_a.empresa).exists()


def test_procesar_acepta_justo_hasta_el_limite_sin_rechazarlo_por_tamano(admin_a, media_tmp):
    """Un CSV de exactamente 10 MB no se rechaza por tamaño (sí por contenido
    inválido, que es otro mensaje)."""
    exacto = b"x" * (10 * 1024 * 1024)
    respuesta = cliente_de(admin_a).post(
        "/procesar", {"archivo": SimpleUploadedFile("exacto.csv", exacto, content_type="text/csv")}, follow=True,
    )
    assert "supera el límite" not in respuesta.content.decode()

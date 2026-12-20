"""
Pruebas de core/permisos.py y del manejo seguro de errores en las vistas.

- @admin_required / @empresa_requerida: una cuenta sin empresa recibe 404
  (en usuarios_nuevo, además, no se crea ninguna empresa nueva).
- @solo_salud funciona por sí solo, sin @login_required encima.
- url_siguiente solo acepta rutas del propio sitio.
- Un error no previsto en procesar / recalcular se registra en el log y al
  usuario solo le llega un mensaje genérico (nunca "Detalle técnico").
"""

import logging

import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse
from django.test import RequestFactory
from django.urls import reverse

from conftest import PASSWORD, cliente_de
from core.models import Empresa
from core.permisos import empresa_requerida, solo_salud, url_siguiente
from predicciones.models import Ejecucion
from predicciones.services.almacenamiento import carpeta_uploads
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

SECRETO = "C:/ruta/interna/secreta.py línea 42"


@pytest.fixture
def admin_sin_empresa(db):
    """Cuenta con rol admin pero sin empresa (p. ej. un superusuario de
    /admin/ al que se le cambió el rol)."""
    return Usuario.objects.create_user(
        username="huerfano", email="huerfano@x.co", password=PASSWORD, nombre="Huérfano", rol=Usuario.ADMIN,
    )


def _peticion(usuario=None, **get):
    """GET de RequestFactory con sesión y mensajes, como lo dejaría el
    middleware, para llamar a una vista decorada directamente."""
    request = RequestFactory().get("/prueba", get)
    SessionMiddleware(lambda r: HttpResponse()).process_request(request)
    request._messages = FallbackStorage(request)
    request.user = usuario if usuario is not None else AnonymousUser()
    return request


# --- Cuenta sin empresa --------------------------------------------------------

def test_usuarios_nuevo_admin_sin_empresa_es_404_y_no_crea_empresa(admin_sin_empresa):
    c = cliente_de(admin_sin_empresa)
    empresas_antes = Empresa.objects.count()

    assert c.get(reverse("usuarios:usuarios_nuevo")).status_code == 404
    r = c.post(reverse("usuarios:usuarios_nuevo"), {
        "nombre": "Nuevo", "username": "nuevo", "email": "nuevo@x.co", "password": PASSWORD, "rol": "empleado",
    })

    assert r.status_code == 404
    assert Empresa.objects.count() == empresas_antes
    assert not Usuario.objects.filter(username="nuevo").exists()


@pytest.mark.parametrize("ruta", ["usuarios:actividad_empresa", "predicciones:index", "predicciones:dashboard"])
def test_cuenta_sin_empresa_es_404_en_pantallas_de_datos(admin_sin_empresa, ruta):
    assert cliente_de(admin_sin_empresa).get(reverse(ruta)).status_code == 404


@pytest.mark.parametrize("ruta", ["core:inicio", "usuarios:perfil"])
def test_inicio_y_perfil_toleran_cuenta_sin_empresa(admin_sin_empresa, ruta):
    """El login lleva a inicio: una cuenta sin empresa la ve sin datos."""
    assert cliente_de(admin_sin_empresa).get(reverse(ruta)).status_code == 200


def test_empresa_requerida_fija_request_empresa(admin_a, admin_sin_empresa):
    vista = empresa_requerida(lambda request: HttpResponse(request.empresa.pk))

    assert vista(_peticion(admin_a)).content.decode() == str(admin_a.empresa.pk)
    with pytest.raises(Http404):
        vista(_peticion(admin_sin_empresa))
    anonimo = vista(_peticion())
    assert anonimo.status_code == 302 and anonimo.url.startswith(reverse("usuarios:login"))


# --- @solo_salud autónomo --------------------------------------------------------

@solo_salud
def _vista_salud(request):
    return HttpResponse(f"ok {request.empresa.pk}")


def test_solo_salud_sin_sesion_redirige_al_login():
    r = _vista_salud(_peticion())
    assert r.status_code == 302 and r.url.startswith(reverse("usuarios:login"))


def test_solo_salud_cuenta_sin_empresa_es_404(admin_sin_empresa):
    with pytest.raises(Http404):
        _vista_salud(_peticion(admin_sin_empresa))


def test_solo_salud_otro_sector_redirige_con_aviso(admin_a, empleado_a):
    request = _peticion(admin_a)
    r = _vista_salud(request)
    assert r.status_code == 302 and r.url == reverse("predicciones:index")
    assert any("sector Salud" in str(m) for m in get_messages(request))

    r = _vista_salud(_peticion(empleado_a))
    assert r.status_code == 302 and r.url == reverse("predicciones:dashboard")


def test_solo_salud_empresa_salud_pasa_y_fija_empresa(admin_a):
    empresa = admin_a.empresa
    empresa.dominio = Empresa.SALUD
    empresa.save()
    r = _vista_salud(_peticion(admin_a))
    assert r.status_code == 200 and r.content.decode() == f"ok {empresa.pk}"


# --- url_siguiente ------------------------------------------------------------------

@pytest.mark.parametrize("parametros,esperado", [
    ({"next": "/catalogo/productos/?q=1"}, "/catalogo/productos/?q=1"),
    ({"siguiente": "/inicio"}, "/inicio"),
    ({"next": "https://malo.example/"}, ""),
    ({"next": "//malo.example/robar"}, ""),
    ({"next": "javascript:alert(1)"}, ""),
    ({"next": "http://testserver.malo.example/"}, ""),
    ({}, ""),
])
def test_url_siguiente(parametros, esperado):
    assert url_siguiente(_peticion(**parametros)) == esperado


def test_login_ignora_next_externo(admin_a):
    from django.test import Client

    r = Client().post(
        reverse("usuarios:login") + "?next=https://malo.example/",
        {"identificador": "ana", "password": PASSWORD},
    )
    assert r.status_code == 302 and r.url == reverse("core:inicio")


# --- Errores no previstos: log sí, detalle al usuario no -----------------------------

def _mensajes(respuesta):
    return " | ".join(str(m) for m in get_messages(respuesta.wsgi_request))


def test_procesar_error_inesperado_no_filtra_detalle(admin_a, media_tmp, monkeypatch, caplog):
    def falla(*args, **kwargs):
        raise RuntimeError(SECRETO)

    monkeypatch.setattr("predicciones.views.ejecutar_flujo", falla)
    archivo = SimpleUploadedFile("ventas.csv", b"Fecha,Producto,Demanda\n2026-01-01,P1,1\n", content_type="text/csv")

    with caplog.at_level(logging.ERROR, logger="predicciones.views"):
        r = cliente_de(admin_a).post(reverse("predicciones:procesar"), {"archivo": archivo})

    assert r.status_code == 302 and r.url == reverse("predicciones:index")
    mensajes = _mensajes(r)
    assert "No se pudo procesar el archivo" in mensajes
    assert "Detalle técnico" not in mensajes and SECRETO not in mensajes
    # El detalle sí queda en el log del servidor, con la traza.
    registro = next(rec for rec in caplog.records if rec.name == "predicciones.views")
    assert registro.levelno == logging.ERROR and registro.exc_info is not None
    assert SECRETO in str(registro.exc_info[1])

    html = cliente_de(admin_a).get(reverse("predicciones:index")).content.decode()
    assert "Detalle técnico" not in html and SECRETO not in html


def test_recalcular_error_inesperado_no_filtra_detalle(admin_a, media_tmp, monkeypatch, caplog):
    empresa = admin_a.empresa
    empresa.dominio = Empresa.SALUD
    empresa.save()
    ruta = carpeta_uploads(empresa) / "ventas.csv"
    ruta.write_text("Fecha,Producto,Demanda\n2026-01-01,P1,1\n", encoding="utf-8")
    Ejecucion.objects.create(empresa=empresa, ruta_csv_origen=str(ruta))

    def falla(*args, **kwargs):
        raise RuntimeError(SECRETO)

    monkeypatch.setattr("catalogo.views.ejecutar_flujo", falla)

    with caplog.at_level(logging.ERROR, logger="catalogo.views"):
        r = cliente_de(admin_a).post(reverse("catalogo:recalcular"))

    assert r.status_code == 302 and r.url == reverse("catalogo:productos_lista")
    mensajes = _mensajes(r)
    assert "No se pudieron recalcular los pronósticos" in mensajes
    assert "Detalle técnico" not in mensajes and SECRETO not in mensajes
    registro = next(rec for rec in caplog.records if rec.name == "catalogo.views")
    assert registro.exc_info is not None and SECRETO in str(registro.exc_info[1])

"""
Pruebas END-TO-END con el cliente de pruebas de Django. Simulan las mismas
peticiones HTTP que manda un navegador — registro, subir un CSV, procesarlo,
crear un empleado, iniciar sesión, ver las pantallas, confirmar y deshacer
un pedido — igual que la validación manual con usuarios de la sección 3.4.4
de la tesis, pero automatizada.

Portado de tests/test_e2e.py de Flask. Allí se necesitaba un MySQL real (y
se saltaba todo el archivo sin él); aquí corre siempre sobre la base de
pruebas en memoria, y todo pasa por POST con su token CSRF verificado.

No ejecutan JavaScript (DataTables, Morris.js): lo que se verifica de punta
a punta es que rutas, sesiones, permisos por rol y base de datos funcionen
juntos.

El recorrido inicial (que incluye correr el pipeline completo, unos 10 s) se
arma UNA sola vez por módulo con django_db_blocker; cada prueba corre luego
en su propia transacción, que se revierte al terminar, así que ninguna
depende de lo que haya hecho otra. Al final se borra la empresa de prueba.
"""

import io
import re

import pandas as pd
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

USERNAME_ADMIN = "admin_e2e_thary_pruebas"
USERNAME_EMPLEADO = "empleado_e2e_thary_pruebas"
PASSWORD_ADMIN = "claveSegura123"
PASSWORD_EMPLEADO = "otraClave123"


def _armar_csv_e2e():
    """Dos productos: SALUD con muy poco inventario (tiene que quedar en
    alerta de reposición sí o sí, para poder probar la confirmación de
    pedidos de forma determinística) y SOBRA con inventario de sobra
    (no debería quedar en alerta)."""
    meses = pd.date_range("2023-01-01", periods=12, freq="MS")
    demanda_salud = [50, 55, 48, 52, 51, 49, 53, 50, 47, 54, 52, 50]
    demanda_sobra = [20, 22, 19, 21, 20, 18, 23, 20, 19, 22, 21, 20]

    filas = []
    for mes, demanda in zip(meses, demanda_salud):
        filas.append({"Fecha": mes, "Codigo": "SALUD", "Cantidad": demanda, "Inventario": 5})
    for mes, demanda in zip(meses, demanda_sobra):
        filas.append({"Fecha": mes, "Codigo": "SOBRA", "Cantidad": demanda, "Inventario": 5000})

    buffer = io.StringIO()
    pd.DataFrame(filas).to_csv(buffer, index=False)
    return buffer.getvalue().encode("utf-8")


def _cliente_csrf():
    """Client que, como un navegador, solo puede hacer POST con el token
    CSRF que le entregó un formulario."""
    return Client(enforce_csrf_checks=True)


def _token(cliente, ruta):
    respuesta = cliente.get(ruta)
    assert respuesta.status_code == 200, ruta
    return cliente.cookies["csrftoken"].value


def _post(cliente, ruta, datos, desde=None, **kwargs):
    """POST con el token CSRF obtenido de la pantalla `desde` (por defecto,
    la misma ruta)."""
    token = _token(cliente, desde or ruta)
    return cliente.post(ruta, {**datos, "csrfmiddlewaretoken": token}, **kwargs)


def _borrar_empresa_de_prueba(empresa_id):
    """Empresa protege sus datos (on_delete=PROTECT): se borra en orden, solo
    lo de la empresa de prueba."""
    from django.contrib.sessions.models import Session

    from core.models import Actividad, Empresa, Pedido, PedidoMovimiento
    from predicciones.models import Ejecucion
    from usuarios.models import Usuario

    Ejecucion.objects.filter(empresa_id=empresa_id).delete()
    PedidoMovimiento.objects.filter(empresa_id=empresa_id).delete()
    Pedido.objects.filter(empresa_id=empresa_id).delete()
    Actividad.objects.filter(empresa_id=empresa_id).delete()
    Usuario.objects.filter(empresa_id=empresa_id).delete()
    Empresa.objects.filter(pk=empresa_id).delete()
    Session.objects.all().delete()


class _Contexto:
    pass


@pytest.fixture(scope="module")
def contexto(django_db_setup, django_db_blocker, tmp_path_factory):
    """Mismo recorrido que la validación manual: registro del administrador,
    carga y procesamiento del historial, creación de una cuenta de personal
    de inventario e inicio de sesión de ese empleado."""
    from django.core.cache import cache

    carpeta = tmp_path_factory.mktemp("e2e_archivos")
    archivos = override_settings(UPLOADS_DIR=carpeta / "uploads", RESULTADOS_DIR=carpeta / "resultados")
    archivos.enable()

    with django_db_blocker.unblock():
        cache.clear()
        ctx = _Contexto()
        ctx.carpeta = carpeta
        ctx.client_admin = _cliente_csrf()

        resp = _post(ctx.client_admin, "/registro", {
            "nombre": "Admin de Prueba",
            "nombre_empresa": "Empresa E2E (Thary - pruebas automatizadas)",
            "username": USERNAME_ADMIN,
            "email": "admin_e2e_thary_pruebas@example.com",
            "password": PASSWORD_ADMIN,
        })
        assert resp.status_code == 302
        assert resp["Location"] == "/inicio"

        from usuarios.models import Usuario
        ctx.empresa_id = Usuario.objects.get(username=USERNAME_ADMIN).empresa_id

        try:
            resp = _post(ctx.client_admin, "/procesar", {
                "archivo": SimpleUploadedFile("catalogo_e2e.csv", _armar_csv_e2e(), content_type="text/csv"),
                "presupuesto": "",
                "horizonte_meses": "3",
            }, desde="/")
            assert resp.status_code == 302
            assert resp["Location"] == "/dashboard"

            resp = _post(ctx.client_admin, "/usuarios/nuevo", {
                "nombre": "Empleado de Prueba",
                "username": USERNAME_EMPLEADO,
                "email": "empleado_e2e_thary_pruebas@example.com",
                "password": PASSWORD_EMPLEADO,
                "rol": "empleado",
            })
            assert resp.status_code == 302

            ctx.client_empleado = _cliente_csrf()
            resp = _post(ctx.client_empleado, "/login", {
                "identificador": USERNAME_EMPLEADO, "password": PASSWORD_EMPLEADO,
            })
            assert resp.status_code == 302
            assert resp["Location"] == "/inicio"
            cache.clear()

            yield ctx
        finally:
            # Se borra la empresa de prueba completa sin importar si alguna
            # prueba falló: nada de esta corrida queda en la base.
            _borrar_empresa_de_prueba(ctx.empresa_id)
            archivos.disable()


@pytest.fixture
def e2e(contexto, db):
    """El contexto del módulo, dentro de la transacción de cada prueba."""
    return contexto


# ---------------------------------------------------------------
# Administrador
# ---------------------------------------------------------------

def test_el_csv_subido_y_los_resultados_quedan_en_la_carpeta_de_la_empresa(e2e):
    hexa = e2e.empresa_id.hex
    assert (e2e.carpeta / "uploads" / hexa / "catalogo_e2e.csv").is_file()
    assert (e2e.carpeta / "resultados" / hexa / "predicciones.csv").is_file()


def test_login_explicito_del_administrador_funciona(e2e):
    """Además del auto-login al registrarse, se prueba la ruta de login en
    sí, como haría un administrador que vuelve otro día."""
    resp = _post(_cliente_csrf(), "/login", {"identificador": USERNAME_ADMIN, "password": PASSWORD_ADMIN})
    assert resp.status_code == 302
    assert resp["Location"] == "/inicio"


def test_login_con_email_tambien_funciona(e2e):
    resp = _post(_cliente_csrf(), "/login", {
        "identificador": "ADMIN_E2E_THARY_PRUEBAS@example.com", "password": PASSWORD_ADMIN,
    })
    assert resp.status_code == 302 and resp["Location"] == "/inicio"


def test_login_con_contrasena_incorrecta_no_entra(e2e):
    resp = _post(_cliente_csrf(), "/login", {
        "identificador": USERNAME_ADMIN, "password": "contraseña-equivocada",
    }, follow=True)
    assert resp.status_code == 200
    assert "incorrectos" in resp.content.decode()
    assert "_auth_user_id" not in resp.client.session


def test_admin_ve_el_panel_tecnico_con_la_comparacion_de_modelos(e2e):
    resp = e2e.client_admin.get("/desarrollo")
    assert resp.status_code == 200
    assert "Juicio de expertos" in resp.content.decode()


def test_admin_descarga_los_resultados_de_su_empresa(e2e):
    resp = e2e.client_admin.get("/descargar/predicciones.csv")
    assert resp.status_code == 200
    assert b"producto_id" in b"".join(resp.streaming_content)


def test_admin_ve_en_la_bitacora_lo_que_hizo(e2e):
    """Subir el archivo y crear la cuenta del empleado quedan registrados
    con su etiqueta legible, no con el valor interno."""
    resp = e2e.client_admin.get("/actividad")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Archivo subido" in html
    assert "Usuario creado" in html


def test_empleado_no_puede_entrar_a_la_pantalla_de_carga_del_admin(e2e):
    """admin_required redirige a un empleado que intente entrar a una
    pantalla de administrador, en vez de mostrársela."""
    resp = e2e.client_empleado.get("/")
    assert resp.status_code == 302
    assert resp["Location"] == "/dashboard"


# ---------------------------------------------------------------
# Personal de inventario
# ---------------------------------------------------------------

@pytest.mark.parametrize("ruta", ["/inicio", "/dashboard", "/inventario", "/presupuesto",
                                  "/calendario", "/reporte-demanda", "/pedido", "/perfil"])
def test_empleado_ve_las_pantallas_de_analisis(e2e, ruta):
    resp = e2e.client_empleado.get(ruta)
    assert resp.status_code == 200, ruta


def test_empleado_ve_la_demanda_pronosticada(e2e):
    resp = e2e.client_empleado.get("/dashboard")
    assert resp.status_code == 200
    assert "SALUD" in resp.content.decode()


def test_empleado_confirma_y_despues_deshace_un_pedido(e2e):
    """SALUD tiene inventario 5 con demanda mensual de ~50 unidades, así que
    queda en alerta sí o sí; se busca su casilla en la pantalla de Pedido en
    vez de asumir el producto_id. Al final, el perfil del empleado muestra
    lo que hizo (en Flask era una prueba aparte que dependía de esta)."""
    cliente = e2e.client_empleado
    html = cliente.get("/pedido").content.decode()
    coincidencia = re.search(r'name="confirmar" value="([^"]+)"', html)
    assert coincidencia is not None, "Se esperaba al menos un producto en alerta (SALUD, con poco inventario)"
    producto_id = coincidencia.group(1)

    resp = _post(cliente, "/pedido/confirmar", {"confirmar": producto_id}, desde="/pedido", follow=True)
    assert resp.status_code == 200
    assert "Se confirmaron 1 pedido" in resp.content.decode()

    html = cliente.get("/pedido").content.decode()
    assert producto_id in html
    assert f'name="confirmar" value="{producto_id}"' not in html  # ya no está pendiente

    resp = _post(cliente, f"/pedido/deshacer/{producto_id}", {}, desde="/pedido", follow=True)
    assert resp.status_code == 200
    assert "Se deshizo la confirmaci" in resp.content.decode()

    html = cliente.get("/pedido").content.decode()
    assert f'name="confirmar" value="{producto_id}"' in html  # vuelve a estar pendiente

    resp = cliente.get("/perfil")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Empleado de Prueba" in html
    assert "pedido_confirmado" in html
    assert "pedido_deshecho" in html


def test_empleado_cierra_sesion(e2e):
    cliente = _cliente_csrf()
    _post(cliente, "/login", {"identificador": USERNAME_EMPLEADO, "password": PASSWORD_EMPLEADO})
    resp = _post(cliente, "/logout", {}, desde="/inicio")
    assert resp.status_code == 302
    assert cliente.get("/dashboard")["Location"].startswith("/login")

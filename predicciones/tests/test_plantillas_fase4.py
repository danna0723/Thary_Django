"""Fase 4: plantillas, filtros y funciones de presentación."""

import re

import pytest
from django.core.cache import cache
from django.test import Client

from core.templatetags.formato import fmt2, item, moneda
from predicciones.presentacion import (
    contexto_calendario,
    contexto_dashboard,
    contexto_inventario,
    contexto_presupuesto,
)


@pytest.fixture
def admin(admin_a):
    return admin_a


@pytest.fixture
def empleado(empleado_a):
    return empleado_a


@pytest.fixture
def con_datos(admin, resultado_guardado):
    return admin


def _cliente(usuario):
    c = Client()
    c.force_login(usuario)
    return c


# --- Filtros --------------------------------------------------------------

def test_moneda():
    assert moneda(1234567) == "1.234.567"
    assert moneda(999.6) == "1.000"
    assert moneda(None) == ""


def test_fmt2_no_depende_del_idioma():
    assert fmt2(3.14159) == "3.14"
    assert fmt2(2) == "2.00"
    assert fmt2(None) == "—"


def test_item():
    assert item({"MAPE (%)": 5.5, "Mediana Error": 1}, "MAPE (%)") == 5.5
    assert item({"a": 1}, "no") is None
    assert item([10, 20], 1) == 20
    assert item([10, 20], "0") == 10
    assert item([10, 20], 5) is None
    assert item(None, "x") is None


# --- Funciones de presentación -------------------------------------------

def test_contexto_dashboard(resultado_django, empresa, db):
    resultado = resultado_django[0]
    ctx = contexto_dashboard(resultado)
    assert ctx["total_meses"] == len(resultado["meses_pronosticados_legibles"])
    assert len(ctx["filas"]) == len(resultado["pronostico_pivot"])
    assert len(ctx["top_demanda"]) <= 10
    assert all(len(f["celdas"]) == ctx["total_meses"] for f in ctx["filas"])


def test_contexto_presupuesto_marca_ya_confirmado(resultado_django):
    resultado = resultado_django[0]
    alertas = [f for f in resultado["reorder"] if f["ordenar"] == "SI"]
    pedidos = {str(alertas[0]["producto_id"]): {"usuario": "Ana"}} if alertas else {}
    ctx = contexto_presupuesto(resultado, pedidos)
    assert len(ctx["alertas"]) == len(alertas)
    if alertas:
        assert sum(1 for f in ctx["alertas"] if f["ya_confirmado"]) == 1
    cantidades = [f["cantidad_sugerida_pedido"] or 0 for f in ctx["alertas"]]
    assert cantidades == sorted(cantidades, reverse=True)
    assert all(0 <= f["dias_para_pedido"] <= 90 and f["ordenar"] == "NO" for f in ctx["proximos"])


def test_contexto_inventario_conteos_abc(resultado_django):
    resultado = resultado_django[0]
    ctx = contexto_inventario(resultado)
    abc = {d["label"][0]: d["value"] for d in ctx["abc_datos"]}
    assert sum(abc.values()) == len(resultado["segmentacion"])
    assert ctx["total_productos"] == len(resultado["reorder"])


def test_contexto_calendario(resultado_django):
    ctx = contexto_calendario(resultado_django[0])
    assert ctx["n_urgentes"] == sum(1 for e in ctx["eventos"] if e["urgente"])


# --- Páginas --------------------------------------------------------------

PAGINAS_ADMIN = [
    "/inicio", "/", "/dashboard", "/inventario", "/presupuesto", "/calendario",
    "/pedido", "/desarrollo", "/usuarios/nuevo", "/perfil", "/actividad",
]


@pytest.mark.parametrize("ruta", PAGINAS_ADMIN)
def test_paginas_admin_renderizan_limpias(con_datos, ruta):
    r = _cliente(con_datos).get(ruta)
    assert r.status_code == 200, ruta
    html = r.content.decode()
    # Ningún resto de sintaxis de plantilla sin resolver.
    assert "{%" not in html and "{{" not in html, ruta
    # Cerrar sesión es POST con CSRF.
    assert 'action="/logout"' in html and "csrfmiddlewaretoken" in html
    # Sin widget del asistente (ASISTENTE_HABILITADO es False por defecto).
    assert "asistente-widget" not in html


def test_json_script_y_decimales_con_punto(con_datos, settings):
    c = _cliente(con_datos)
    assert 'id="datos-demanda-top"' in c.get("/dashboard").content.decode()
    inv = c.get("/inventario").content.decode()
    assert 'id="datos-abc"' in inv and 'id="datos-valor-inventario"' in inv
    assert 'id="datos-calendario"' in c.get("/calendario").content.decode()
    # es-co usaría coma decimal; localize off en base.html lo evita.
    for ruta in ("/dashboard", "/presupuesto", "/inventario", "/desarrollo"):
        html = c.get(ruta).content.decode()
        for valor in re.findall(r'data-valor="([^"]*)"', html):
            assert "," not in valor, (ruta, valor)
        for ancho in re.findall(r'style="width: ([^;]*);', html):
            assert "," not in ancho, (ruta, ancho)


def test_empleado_ve_pantallas_de_analisis_sin_menu_admin(con_datos, empleado):
    c = _cliente(empleado)
    for ruta in ("/inicio", "/dashboard", "/presupuesto", "/pedido"):
        html = c.get(ruta).content.decode()
        assert "Panel técnico" not in html, ruta
    assert c.get("/desarrollo").status_code == 302


def test_sin_datos_para_empleado(empleado):
    r = _cliente(empleado).get("/dashboard")
    assert r.status_code == 200 and "Todavía no hay datos" in r.content.decode()


def test_login_registro_y_429(db):
    c = Client()
    for ruta in ("/login", "/registro"):
        html = c.get(ruta).content.decode()
        assert "csrfmiddlewaretoken" in html and "{%" not in html
    cache.clear()
    estados = [Client().post("/login", {"identificador": "x", "password": "y"}).status_code for _ in range(12)]
    assert 429 in estados


def test_login_mensaje_de_error_aparece(db):
    c = Client()
    r = c.post("/login", {"identificador": "nadie", "password": "mal"}, follow=True)
    assert "Usuario o contraseña incorrectos." in r.content.decode()


def test_logout_solo_por_post(admin):
    c = _cliente(admin)
    assert c.get("/logout").status_code == 405
    assert c.post("/logout").status_code == 302

"""
Historial de pedidos (corrección E de la revisión, ciclo de pedidos).

Pedido guarda el estado vigente por producto; PedidoMovimiento guarda cada
confirmación y cada deshacer. Estas pruebas comprueban que un segundo
pedido del mismo producto no borra el primero del historial, y que deshacer
deja registro con la cantidad que tenía.

Portado de tests/test_historial_pedidos.py de Flask (que necesitaba MySQL).
"""

import uuid

import pytest

from conftest import cliente_de
from core.services.pedidos import (
    cargar_movimientos,
    cargar_pedidos,
    quitar_pedido,
    registrar_pedido,
)
from predicciones.services.persistencia import guardar_resultado

pytestmark = pytest.mark.django_db


@pytest.fixture
def empresa(empresa_a):
    return empresa_a


def test_segundo_pedido_no_borra_el_primero_del_historial(empresa):
    registrar_pedido(empresa, "P1", "Proveedor X", 10, 100.0, "ana")
    registrar_pedido(empresa, "P1", "Proveedor Y", 25, 260.0, "beto")

    # El estado vigente es el último pedido.
    vigente = cargar_pedidos(empresa)["P1"]
    assert vigente["cantidad"] == 25
    assert vigente["proveedor"] == "Proveedor Y"

    # El historial conserva los dos.
    movimientos = cargar_movimientos(empresa, "P1")
    assert [m["accion"] for m in movimientos] == ["confirmado", "confirmado"]
    assert [m["cantidad"] for m in movimientos] == [10, 25]
    assert [m["usuario"] for m in movimientos] == ["ana", "beto"]


def test_deshacer_queda_en_el_historial_con_la_cantidad_que_tenia(empresa):
    registrar_pedido(empresa, "P1", "Proveedor X", 10, 100.0, "ana")
    quitar_pedido(empresa, "P1")

    assert "P1" not in cargar_pedidos(empresa)
    movimientos = cargar_movimientos(empresa, "P1")
    assert [m["accion"] for m in movimientos] == ["confirmado", "deshecho"]
    assert movimientos[1]["cantidad"] == 10
    assert movimientos[1]["usuario"] == "ana"


def test_deshacer_sin_pedido_no_registra_nada(empresa):
    quitar_pedido(empresa, "P9")
    assert cargar_movimientos(empresa) == []


def test_historial_separa_empresas_y_productos(empresa, empresa_b):
    registrar_pedido(empresa, "P1", "X", 1, 1.0, "ana")
    registrar_pedido(empresa, "P2", "X", 2, 2.0, "ana")

    assert len(cargar_movimientos(empresa)) == 2
    assert len(cargar_movimientos(empresa, "P1")) == 1
    assert cargar_movimientos(empresa_b) == []
    assert cargar_movimientos(uuid.uuid4()) == []


def test_pantalla_pedido_muestra_el_historial(admin_a):
    empresa = admin_a.empresa
    guardar_resultado({"horizonte_meses": 1, "pronostico_futuro": [{
        "producto_id": "P1", "nombre_producto": "Prod P1", "categoria": "T", "mes_pronosticado": "2026-07",
        "horizonte": 1, "prediccion_xgboost": 10.0, "prediccion_regresion_lineal": 10.0,
        "prediccion_baseline": 10.0, "prediccion_final": 10.0, "prediccion_min": 10.0,
        "prediccion_max": 10.0, "estado_error": "medido", "metodo_usado": "Media móvil",
    }]}, empresa)
    registrar_pedido(empresa, "P1", "Proveedor X", 10, 100.0, "ana")
    registrar_pedido(empresa, "P1", "Proveedor Y", 25, 260.0, "beto")
    quitar_pedido(empresa, "P1")

    respuesta = cliente_de(admin_a).get("/pedido")
    assert respuesta.status_code == 200
    html = respuesta.content.decode()

    assert "Historial de movimientos" in html
    assert "Proveedor X" in html and "Proveedor Y" in html
    assert "Deshecho" in html
    assert "beto" in html

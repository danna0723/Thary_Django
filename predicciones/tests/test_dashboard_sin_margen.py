"""
D3 de punta a punta: el dashboard (HTML real, servido por la vista) advierte
que un producto sin margen medido no es confiable, y no lo advierte en un
producto con margen medido.

Portado de tests/test_dashboard_sin_margen.py de Flask: allí se necesitaba
MySQL (y se saltaba sin él); aquí corre siempre sobre la base de pruebas.
"""

import pytest

from conftest import cliente_de
from predicciones.services.persistencia import guardar_resultado

pytestmark = pytest.mark.django_db


def _fila(producto_id, estado_error, mes, horizonte):
    return {
        "producto_id": producto_id, "nombre_producto": f"Prod {producto_id}", "categoria": "T",
        "mes_pronosticado": mes, "horizonte": horizonte, "prediccion_xgboost": 10.0,
        "prediccion_regresion_lineal": 10.0, "prediccion_baseline": 10.0, "prediccion_final": 10.0,
        "prediccion_min": 10.0, "prediccion_max": 10.0, "estado_error": estado_error,
        "metodo_usado": "Media móvil",
    }


def _html_dashboard(usuario):
    respuesta = cliente_de(usuario).get("/dashboard")
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def test_dashboard_advierte_sin_margen_solo_en_el_producto_sin_margen(admin_a):
    guardar_resultado({"horizonte_meses": 2, "pronostico_futuro": [
        _fila("SINMARGEN", "no disponible", "2026-07", 1),
        _fila("CONMARGEN", "medido", "2026-07", 1),
        _fila("SINMARGEN", "no disponible", "2026-08", 2),
        _fila("CONMARGEN", "medido", "2026-08", 2),
    ]}, admin_a.empresa)

    html = _html_dashboard(admin_a)
    assert "Prod SINMARGEN" in html
    assert "Prod CONMARGEN" in html
    # Icono por mes (2 meses) + icono del total del producto sin margen.
    assert html.count("Sin margen medido") == 3
    assert "sin error histórico" in html
    assert "margen descriptivo" in html


def test_dashboard_lista_los_productos_sin_pronostico(admin_a):
    """C1: un producto del archivo que no tiene pronóstico (historial menor a
    4 meses) aparece en un aviso del dashboard, para que no quede oculto."""
    segmentacion = [
        {"producto_id": "CONMARGEN", "nombre_producto": "Prod CONMARGEN", "categoria": "T",
         "demanda_total": 10.0, "media": 1.0, "desviacion": 0.5, "cv": 0.5, "variabilidad": "Baja",
         "demanda_acumulada_pct": 50.0, "categoria_abc": "A", "metodo_campeon": "Media móvil",
         "mae_media_movil": 1.0, "mae_regresion_lineal": 1.0, "mae_xgboost": 1.0,
         "proveedor_principal": None, "proveedor_alterno": None},
        {"producto_id": "CORTO", "nombre_producto": "Prod CORTO", "categoria": "T",
         "demanda_total": 4.0, "media": 2.0, "desviacion": 0.0, "cv": 0.0, "variabilidad": "Baja",
         "demanda_acumulada_pct": 100.0, "categoria_abc": "C", "metodo_campeon": "Media móvil",
         "mae_media_movil": None, "mae_regresion_lineal": None, "mae_xgboost": None,
         "proveedor_principal": None, "proveedor_alterno": None},
    ]
    guardar_resultado({"horizonte_meses": 1, "segmentacion": segmentacion,
                       "pronostico_futuro": [_fila("CONMARGEN", "medido", "2026-07", 1)]}, admin_a.empresa)

    html = _html_dashboard(admin_a)
    assert "1 producto(s) no tienen pronóstico" in html
    assert "menos de 4 meses de historial" in html
    assert "Prod CORTO" in html.split("no entran en el pronóstico")[1].split("</div>")[0]

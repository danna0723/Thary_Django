"""Prueba de equivalencia (golden): la salida del motor trasladado a Django
debe ser idéntica a la del motor original de Flask con el mismo CSV.

La carpeta de Flask solo se LEE: el subproceso corre con
PYTHONDONTWRITEBYTECODE=1 y escribe sus resultados en un directorio
temporal. Si la carpeta no existe, la prueba se omite.
"""
import os
import pickle
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

RAIZ_FLASK = Path(
    os.environ.get(
        "FLASK_PROJECT_DIR",
        r"C:\Users\Home\Desktop\proyecto_tesis\sistema_prediccion_inventario",
    )
)
RUNNER = Path(__file__).with_name("flask_runner.py")

pytestmark = pytest.mark.golden

TABLAS = [
    "metricas",
    "predicciones",
    "reorder",
    "segmentacion",
    "pronostico_futuro",
    "validacion_cruzada_detalle",
    "pronostico_pivot",
]
ESCALARES = [
    "mape_final", "wape_final", "horizonte_meses", "presupuesto_capital_trabajo",
    "presupuesto_por_producto", "costo_total_pedidos_urgentes", "valor_total_inventario",
    "productos_sin_dato_inventario", "productos_en_alerta", "features_regresion_lineal",
    "meses_pronosticados", "meses_pronosticados_legibles",
    "seleccion_metodo_con_fuga", "evaluacion_horizonte_productos_sin_pronostico",
]
ARCHIVOS_CSV = [
    "predicciones.csv", "evaluacion_modelos.csv", "reorder_table.csv",
    "segmentacion_productos.csv", "pronostico_futuro.csv",
]
ARCHIVOS_JSON = ["feature_columns.json", "validacion_cruzada.json"]


@pytest.fixture(scope="module")
def resultado_flask(tmp_path_factory, csv_clinica):
    if not (RAIZ_FLASK / "app" / "services" / "prediccion").is_dir():
        pytest.skip(f"No se encontró el proyecto Flask en {RAIZ_FLASK}")
    carpeta = tmp_path_factory.mktemp("resultados_flask")
    pkl = carpeta / "resultado.pkl"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        [sys.executable, "-B", str(RUNNER), str(RAIZ_FLASK), str(csv_clinica), str(carpeta), str(pkl)],
        env=env, cwd=str(carpeta), capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    with open(pkl, "rb") as f:
        return pickle.load(f), carpeta


@pytest.mark.parametrize("clave", TABLAS)
def test_tablas_iguales(clave, resultado_flask, resultado_django):
    flask, _ = resultado_flask
    django, _ = resultado_django
    assert_frame_equal(pd.DataFrame(django[clave]), pd.DataFrame(flask[clave]), check_exact=True)


def test_resumen_validacion_cruzada(resultado_flask, resultado_django):
    flask, _ = resultado_flask
    django, _ = resultado_django
    assert django["validacion_cruzada_resumen"] == flask["validacion_cruzada_resumen"]


def test_evaluacion_horizonte(resultado_flask, resultado_django):
    flask, _ = resultado_flask
    django, _ = resultado_django
    assert django["evaluacion_horizonte"] == flask["evaluacion_horizonte"]


@pytest.mark.parametrize("clave", ESCALARES)
def test_escalares_iguales(clave, resultado_flask, resultado_django):
    assert resultado_django[0][clave] == resultado_flask[0][clave]


def test_mismas_claves(resultado_flask, resultado_django):
    assert set(resultado_django[0]) == set(resultado_flask[0])


@pytest.mark.parametrize("nombre", ARCHIVOS_CSV)
def test_csv_exportados_iguales(nombre, resultado_flask, resultado_django):
    f = pd.read_csv(resultado_flask[1] / nombre)
    d = pd.read_csv(resultado_django[1] / nombre)
    assert_frame_equal(d, f, check_exact=True)


@pytest.mark.parametrize("nombre", ARCHIVOS_JSON)
def test_json_exportados_iguales(nombre, resultado_flask, resultado_django):
    assert (resultado_django[1] / nombre).read_bytes() == (resultado_flask[1] / nombre).read_bytes()


def test_modelo_xgboost_igual(resultado_flask, resultado_django):
    nombre = "modelo_xgboost_demanda.json"
    assert (resultado_django[1] / nombre).read_bytes() == (resultado_flask[1] / nombre).read_bytes()


def test_mismos_archivos_generados(resultado_flask, resultado_django):
    f = {p.name for p in resultado_flask[1].iterdir() if p.name != "resultado.pkl"}
    d = {p.name for p in resultado_django[1].iterdir()}
    assert d == f

"""Persistencia (guardar_resultado / cargar_ultima_corrida) con el resultado
real del pipeline sobre el CSV de ejemplo."""
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from predicciones.models import Ejecucion, PronosticoFuturo
from predicciones.services.persistencia import (
    TABLAS_RESULTADO,
    cargar_ultima_corrida,
    guardar_resultado,
)

pytestmark = pytest.mark.django_db


def _ordenado(df):
    return df.reset_index(drop=True)


def test_sin_corridas_devuelve_none(empresa):
    assert cargar_ultima_corrida(empresa) is None


def test_ida_y_vuelta(empresa, resultado_django):
    resultado, _ = resultado_django
    ejecucion_id = guardar_resultado(resultado, empresa)
    assert Ejecucion.objects.get(pk=ejecucion_id).empresa_id == empresa.pk

    cargado = cargar_ultima_corrida(empresa)

    for clave in ("mape_final", "wape_final", "horizonte_meses", "presupuesto_capital_trabajo",
                  "presupuesto_por_producto", "costo_total_pedidos_urgentes",
                  "valor_total_inventario", "productos_sin_dato_inventario",
                  "productos_en_alerta", "features_regresion_lineal"):
        assert cargado[clave] == resultado[clave], clave

    for clave in TABLAS_RESULTADO:
        original = pd.DataFrame(resultado[clave])
        recuperado = pd.DataFrame(cargado[clave])
        if original.empty:
            assert recuperado.empty, clave
            continue
        if "fecha" in original.columns:
            original["fecha"] = original["fecha"].astype(str)
        # El orden de columnas lo da el modelo ORM, no el DataFrame original.
        assert set(recuperado.columns) == set(original.columns), clave
        assert_frame_equal(
            _ordenado(recuperado[list(original.columns)]), _ordenado(original),
            check_dtype=False, check_exact=False, rtol=1e-9, obj=clave,
        )

    assert cargado["meses_pronosticados"] == resultado["meses_pronosticados"]
    assert cargado["meses_pronosticados_legibles"] == resultado["meses_pronosticados_legibles"]
    assert cargado["pronostico_pivot"] == resultado["pronostico_pivot"]


def test_devuelve_la_corrida_mas_reciente(empresa, resultado_django):
    resultado, _ = resultado_django
    primera = guardar_resultado({**resultado, "horizonte_meses": 3}, empresa)
    segunda = guardar_resultado({**resultado, "horizonte_meses": 5}, empresa)
    assert segunda > primera
    assert cargar_ultima_corrida(empresa)["horizonte_meses"] == 5


def test_aislamiento_entre_empresas(empresa, otra_empresa, resultado_django):
    resultado, _ = resultado_django
    guardar_resultado(resultado, empresa)
    assert cargar_ultima_corrida(otra_empresa) is None
    assert PronosticoFuturo.objects.filter(ejecucion__empresa=otra_empresa).count() == 0


def test_columna_desconocida_es_error(empresa, resultado_django):
    resultado, _ = resultado_django
    malo = {**resultado, "reorder": [{**resultado["reorder"][0], "columna_inventada": 1}]}
    with pytest.raises(ValueError, match="columna_inventada"):
        guardar_resultado(malo, empresa)
    # La transacción se revierte: no queda una ejecución a medias.
    assert Ejecucion.objects.de_empresa(empresa).count() == 0

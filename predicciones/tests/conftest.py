"""Fixtures propias de predicciones/tests. Las compartidas (empresas,
cuentas, media_tmp, csv_clinica, resultado_django...) están en el
conftest.py de la raíz."""

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
CSV_CLINICA = FIXTURES / "clinica_farmacia_2021.csv"
PLANTILLA = Path(__file__).resolve().parents[2] / "static" / "plantilla_thary.csv"


# Nombres usados por las pruebas de la fase 2 (persistencia y almacenamiento).
@pytest.fixture
def empresa(empresa_a):
    return empresa_a


@pytest.fixture
def otra_empresa(empresa_b):
    return empresa_b

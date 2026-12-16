import uuid
from pathlib import Path

import pytest

from core.models import Empresa

FIXTURES = Path(__file__).parent / "fixtures"
CSV_CLINICA = FIXTURES / "clinica_farmacia_2021.csv"
PLANTILLA = Path(__file__).resolve().parents[2] / "static" / "plantilla_thary.csv"


@pytest.fixture(scope="session")
def csv_clinica():
    return CSV_CLINICA


@pytest.fixture(scope="session")
def resultado_django(tmp_path_factory):
    """Corre el pipeline Django una sola vez para toda la sesión de pruebas."""
    from predicciones.services.sistema_prediccion import ejecutar_sistema

    carpeta = tmp_path_factory.mktemp("resultados_django")
    resultado = ejecutar_sistema(str(CSV_CLINICA), str(carpeta))
    return resultado, carpeta


@pytest.fixture
def empresa(db):
    return Empresa.objects.create(nombre_empresa="Empresa A")


@pytest.fixture
def otra_empresa(db):
    return Empresa.objects.create(nombre_empresa="Empresa B")

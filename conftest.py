"""
Fixtures compartidas por toda la suite (predicciones/tests y core/tests).

Dos empresas con sus cuentas:
  empresa_a: admin_a (admin) y empleado_a (empleado)
  empresa_b: admin_b (admin)
Las cuentas se crean con usuarios.services.crear_usuario, el mismo camino
que usan las vistas, así que valen las mismas reglas que en producción.
"""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import Client

RAIZ = Path(__file__).resolve().parent
CSV_CLINICA = RAIZ / "predicciones" / "tests" / "fixtures" / "clinica_farmacia_2021.csv"
PASSWORD = "secreto1"


@pytest.fixture(autouse=True)
def _cache_limpia():
    """django-ratelimit cuenta los intentos en la caché: sin vaciarla, los
    POST a /login de una prueba consumirían el cupo de la siguiente."""
    cache.clear()
    yield
    cache.clear()


# --- Empresas y cuentas -----------------------------------------------------

@pytest.fixture
def empresa_a(db):
    from core.models import Empresa

    return Empresa.objects.create(nombre_empresa="Empresa A")


@pytest.fixture
def empresa_b(db):
    from core.models import Empresa

    return Empresa.objects.create(nombre_empresa="Empresa B")


def _crear(nombre, username, rol, empresa):
    from usuarios.services import crear_usuario

    usuario, error = crear_usuario(nombre, username, f"{username}@x.co", PASSWORD, rol=rol, empresa=empresa)
    assert error is None, error
    return usuario


@pytest.fixture
def admin_a(empresa_a):
    return _crear("Ana", "ana", "admin", empresa_a)


@pytest.fixture
def empleado_a(empresa_a):
    return _crear("Eva", "eva", "empleado", empresa_a)


@pytest.fixture
def admin_b(empresa_b):
    return _crear("Beto", "beto", "admin", empresa_b)


def cliente_de(usuario):
    """Client con sesión iniciada (sin pasar por /login ni su límite)."""
    c = Client()
    c.force_login(usuario)
    return c


@pytest.fixture
def cliente_admin(admin_a):
    return cliente_de(admin_a)


# --- Archivos ---------------------------------------------------------------

@pytest.fixture
def media_tmp(settings, tmp_path):
    """Carpetas de uploads y resultados propias de cada prueba."""
    settings.UPLOADS_DIR = tmp_path / "uploads"
    settings.RESULTADOS_DIR = tmp_path / "resultados"
    return tmp_path


# --- Pipeline de predicción -------------------------------------------------

@pytest.fixture(scope="session")
def csv_clinica():
    return CSV_CLINICA


@pytest.fixture(scope="session")
def resultado_django(tmp_path_factory):
    """Corre el pipeline Django una sola vez para toda la sesión de pruebas
    (el CSV clínico tarda decenas de segundos). Devuelve (resultado, carpeta)."""
    from predicciones.services.sistema_prediccion import ejecutar_sistema

    carpeta = tmp_path_factory.mktemp("resultados_django")
    resultado = ejecutar_sistema(str(CSV_CLINICA), str(carpeta))
    return resultado, carpeta


@pytest.fixture
def resultado_guardado(empresa_a, media_tmp, resultado_django):
    """La corrida de la sesión, guardada en la base para empresa_a y con sus
    archivos (CSV exportados, gráficas, modelo) copiados a la carpeta de
    resultados de empresa_a, como si su admin hubiera subido el CSV."""
    from predicciones.services.almacenamiento import carpeta_resultados
    from predicciones.services.persistencia import guardar_resultado

    resultado, carpeta_origen = resultado_django
    destino = carpeta_resultados(empresa_a)
    for archivo in carpeta_origen.iterdir():
        if archivo.is_file():
            shutil.copy2(archivo, destino / archivo.name)

    return SimpleNamespace(
        empresa=empresa_a,
        ejecucion_id=guardar_resultado(resultado, empresa_a),
        resultado=resultado,
        carpeta=destino,
    )

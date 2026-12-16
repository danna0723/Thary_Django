import uuid

import pytest

from predicciones.services import almacenamiento


@pytest.fixture(autouse=True)
def raices_temporales(settings, tmp_path):
    settings.UPLOADS_DIR = tmp_path / "uploads"
    settings.RESULTADOS_DIR = tmp_path / "resultados"


def test_carpetas_aisladas_por_empresa_hex(empresa, otra_empresa, settings):
    up_a = almacenamiento.carpeta_uploads(empresa)
    res_a = almacenamiento.carpeta_resultados(empresa)
    up_b = almacenamiento.carpeta_uploads(otra_empresa)

    assert up_a == settings.UPLOADS_DIR / empresa.id.hex
    assert res_a == settings.RESULTADOS_DIR / empresa.id.hex
    assert up_a != up_b
    assert up_a.is_dir() and res_a.is_dir() and up_b.is_dir()
    assert len(up_a.name) == 32


def test_acepta_uuid_o_string(settings):
    u = uuid.uuid4()
    assert almacenamiento.carpeta_uploads(u) == almacenamiento.carpeta_uploads(str(u))
    assert almacenamiento.carpeta_uploads(u).name == u.hex


def test_nombre_archivo_seguro():
    assert almacenamiento.nombre_archivo_seguro("../../etc/passwd") == "passwd"
    assert almacenamiento.nombre_archivo_seguro("mi archivo (1).csv") == "mi_archivo_1.csv"
    assert almacenamiento.nombre_archivo_seguro("ñandú.csv") == "nandu.csv"
    assert almacenamiento.nombre_archivo_seguro("..") == ""


def test_guardar_csv_subido(empresa, csv_clinica, settings):
    from django.core.files.uploadedfile import SimpleUploadedFile

    contenido = csv_clinica.read_bytes()
    ruta = almacenamiento.guardar_csv_subido(
        empresa, SimpleUploadedFile("../datos x.csv", contenido)
    )
    assert ruta.parent == settings.UPLOADS_DIR / empresa.id.hex
    assert ruta.name == "datos_x.csv"
    assert ruta.read_bytes() == contenido


def test_guardar_csv_nombre_invalido(empresa):
    from django.core.files.uploadedfile import SimpleUploadedFile

    with pytest.raises(ValueError):
        almacenamiento.guardar_csv_subido(empresa, SimpleUploadedFile("***", b"x"))


def test_ruta_resultado_rechaza_claves_desconocidas(empresa):
    with pytest.raises(KeyError):
        almacenamiento.ruta_resultado(empresa, "../../secreto")
    assert almacenamiento.ruta_resultado(empresa, "predicciones").name == "predicciones.csv"


def test_respaldo_resultados_dir(settings, csv_clinica, monkeypatch):
    """ejecutar_sistema usa settings.RESULTADOS_DIR si no recibe carpeta."""
    from predicciones.services import sistema_prediccion

    def falso_cargar(_):
        raise RuntimeError("detener aquí")

    monkeypatch.setattr(sistema_prediccion, "cargar_y_limpiar", falso_cargar)
    with pytest.raises(RuntimeError):
        sistema_prediccion.ejecutar_sistema(str(csv_clinica))
    assert settings.RESULTADOS_DIR.is_dir()


def test_plantilla_existe():
    from predicciones.tests.conftest import PLANTILLA

    assert PLANTILLA.is_file()

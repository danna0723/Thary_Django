"""
Almacenamiento en disco aislado por empresa.

Reemplaza carpeta_uploads() / carpeta_resultados() de app/routes/main.py
(Flask), que colgaban de app/uploads/ y app/resultados/. Aquí las raíces son
settings.UPLOADS_DIR y settings.RESULTADOS_DIR (dentro de MEDIA_ROOT) y cada
empresa tiene su subcarpeta con su UUID en hexadecimal (empresa.id.hex), el
mismo formato de 32 caracteres que usaba Flask.
"""

import os
import re
import unicodedata
import uuid
from pathlib import Path

from django.conf import settings

# Mismos nombres que ARCHIVOS_RESULTADO en app/routes/main.py.
ARCHIVOS_RESULTADO = {
    "modelo": "modelo_xgboost_demanda.json",
    "features": "feature_columns.json",
    "predicciones": "predicciones.csv",
    "evaluacion": "evaluacion_modelos.csv",
    "reorder": "reorder_table.csv",
    "segmentacion": "segmentacion_productos.csv",
    "pronostico_futuro": "pronostico_futuro.csv",
    "validacion_cruzada": "validacion_cruzada.json",
    "importancia": "xgb_feature_importance.png",
    "segmentacion_grafica": "segmentacion_abc_variabilidad.png",
}


def _id_empresa_hex(empresa):
    """Acepta una Empresa, un UUID o un string (con o sin guiones)."""
    valor = getattr(empresa, "pk", empresa)
    if not isinstance(valor, uuid.UUID):
        valor = uuid.UUID(str(valor))
    return valor.hex


def _carpeta_de_empresa(raiz, empresa):
    raiz = Path(raiz)
    ruta = raiz / _id_empresa_hex(empresa)
    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


def carpeta_uploads(empresa):
    """Carpeta de CSV subidos de una empresa: UPLOADS_DIR/<empresa.id.hex>."""
    return _carpeta_de_empresa(settings.UPLOADS_DIR, empresa)


def carpeta_resultados(empresa):
    """Carpeta de salida del pipeline de una empresa:
    RESULTADOS_DIR/<empresa.id.hex>."""
    return _carpeta_de_empresa(settings.RESULTADOS_DIR, empresa)


def nombre_archivo_seguro(nombre):
    """Equivalente a werkzeug.utils.secure_filename (Flask): sin rutas, sin
    espacios, solo ASCII [A-Za-z0-9_.-]."""
    nombre = unicodedata.normalize("NFKD", os.path.basename(str(nombre or "").replace("\\", "/")))
    nombre = nombre.encode("ascii", "ignore").decode("ascii")
    nombre = re.sub(r"[^A-Za-z0-9_.-]", "", nombre.replace(" ", "_")).strip("._")
    return nombre


def guardar_csv_subido(empresa, archivo):
    """Guarda un archivo subido (UploadedFile de Django) en la carpeta de
    uploads de la empresa y devuelve su ruta. Lanza ValueError si el nombre
    no es utilizable."""
    nombre = nombre_archivo_seguro(getattr(archivo, "name", ""))
    if not nombre:
        raise ValueError("Nombre de archivo no válido.")
    ruta = carpeta_uploads(empresa) / nombre
    with open(ruta, "wb") as destino:
        for trozo in archivo.chunks():
            destino.write(trozo)
    return ruta


def rutas_resultado(empresa):
    """{clave: ruta} de los archivos de resultado de la empresa (existan o
    no todavía), como armaba main.py con ARCHIVOS_RESULTADO."""
    carpeta = carpeta_resultados(empresa)
    return {clave: carpeta / nombre for clave, nombre in ARCHIVOS_RESULTADO.items()}


def ruta_resultado(empresa, clave):
    """Ruta de un archivo de resultado concreto. KeyError si la clave no es
    una de ARCHIVOS_RESULTADO (evita path traversal con nombres del cliente)."""
    return carpeta_resultados(empresa) / ARCHIVOS_RESULTADO[clave]

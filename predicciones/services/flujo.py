"""
Pronóstico en dos niveles para empresas del dominio salud.

El motor (predicciones/services/prediccion/ y sistema_prediccion.py) no se
toca: solo recibe la ruta de un CSV. Por eso el trabajo del catálogo se hace
ANTES de llamarlo, preparando CSV derivados del que subió el usuario:

  1. detalle: el CSV original sin los productos deshabilitados -> un
     pronóstico por presentación (producto hijo).
  2. consolidado: las ventas históricas de los hijos sumadas por producto
     madre (los hijos sin madre quedan tal cual) -> un pronóstico por madre.

En el resto de dominios se corre el pipeline de siempre (una sola corrida).

Las consultas y reglas del catálogo (qué está deshabilitado, quién es madre
de quién, alta de códigos nuevos) vienen de catalogo.services: la
dependencia va en un solo sentido, predicciones -> catalogo -> core.
"""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from django.db import transaction

from catalogo.services import codigo_de, codigos_deshabilitados, mapa_madres, sincronizar_productos
from predicciones.models import Ejecucion
from predicciones.services.almacenamiento import carpeta_resultados, carpeta_uploads
from predicciones.services.persistencia import guardar_resultado
from predicciones.services.prediccion.carga_datos import _renombrar_columnas, cargar_y_limpiar
from predicciones.services.sistema_prediccion import ejecutar_sistema

# Cómo se combinan los hijos de una misma madre, por columna interna del CSV.
# Paso 1 (hijo, mes) replica agregar_mensual del motor; paso 2 (madre, mes)
# junta los hijos: ventas e inventario se suman, costos y precios se promedian.
_PROMEDIO_MENSUAL = ["precio", "inventario", "costo_unitario"]
_PRIMERO = [
    "categoria", "nombre_producto", "lead_time_semanas", "costo_pedido",
    "porcentaje_costo_mantenimiento", "proveedor_principal", "proveedor_alterno",
]


def _suma_o_nan(serie):
    """Suma que devuelve NaN (no 0) si ningún hijo tiene el dato."""
    return serie.sum(min_count=1)


_ENTRE_HIJOS = {
    "demanda": "sum",
    "inventario": _suma_o_nan,
    "precio": "mean",
    "costo_unitario": "mean",
    "costo_pedido": "mean",
    "porcentaje_costo_mantenimiento": "mean",
    "lead_time_semanas": "max",  # conservador: el hijo que más tarda en llegar
    "categoria": "first",
    "nombre_producto": "first",
    "proveedor_principal": "first",
    "proveedor_alterno": "first",
}


# --- Lectura y preparación de los CSV ---------------------------------------

def leer_ventas(ruta_csv):
    """DataFrame limpio del CSV con la misma lectura que usa el motor
    (sinónimos de columnas, descarte del mes incompleto, tipos)."""
    return cargar_y_limpiar(str(ruta_csv))


def filtrar_habilitados(empresa, df):
    deshabilitados = codigos_deshabilitados(empresa)
    if not deshabilitados:
        return df
    return df[~df["producto_id"].map(codigo_de).isin(deshabilitados)]


def consolidar_por_madre(empresa, df):
    """Suma las ventas históricas de los hijos de cada producto madre.
    Devuelve un DataFrame con columnas internas del motor y una fila por
    (código, mes), fechada el último día del mes para que el motor no lo
    tome por un mes incompleto."""
    madres = mapa_madres(empresa)
    codigos = df["producto_id"].map(codigo_de)
    codigos_madre = {m.codigo for m in madres.values()}
    sin_madre = set(codigos) - set(madres)
    choque = codigos_madre & sin_madre
    if choque:
        raise ValueError(
            "El código de un producto madre coincide con el de un producto sin madre asignada: "
            f"{', '.join(sorted(choque))}. Cambia uno de los dos códigos en el catálogo."
        )

    df = df.copy()
    df["_hijo"] = codigos
    df["_grupo"] = codigos.map(lambda c: madres[c].codigo if c in madres else c)
    df["_mes"] = df["fecha"].dt.to_period("M")

    por_hijo_agg = {"demanda": "sum"}
    por_hijo_agg.update({c: "mean" for c in _PROMEDIO_MENSUAL if c in df.columns})
    por_hijo_agg.update({c: "first" for c in _PRIMERO if c in df.columns})
    por_hijo = df.groupby(["_grupo", "_hijo", "_mes"], sort=False).agg(por_hijo_agg).reset_index()

    entre_hijos = {c: f for c, f in _ENTRE_HIJOS.items() if c in por_hijo.columns}
    consolidado = por_hijo.groupby(["_grupo", "_mes"], sort=True).agg(entre_hijos).reset_index()

    descripciones = {m.codigo: m.descripcion for m in madres.values()}
    if descripciones:
        nombre_madre = consolidado["_grupo"].map(descripciones)
        if "nombre_producto" in consolidado.columns:
            consolidado["nombre_producto"] = nombre_madre.fillna(consolidado["nombre_producto"])
        else:
            consolidado["nombre_producto"] = nombre_madre

    consolidado["fecha"] = consolidado["_mes"].dt.to_timestamp(how="end").dt.normalize()
    consolidado["producto_id"] = consolidado["_grupo"]
    columnas = ["fecha", "producto_id", "demanda"] + [
        c for c in consolidado.columns if c not in ("fecha", "producto_id", "demanda", "_grupo", "_mes")
    ]
    return consolidado[columnas]


def _csv_detalle(empresa, ruta_csv):
    """Ruta del CSV para la corrida de detalle: el original si no hay nada
    que excluir; si no, una copia sin los productos deshabilitados (leída
    igual que el motor y con encabezados ya normalizados)."""
    deshabilitados = codigos_deshabilitados(empresa)
    crudo = _renombrar_columnas(pd.read_csv(ruta_csv))
    if "producto_id" not in crudo.columns:
        return ruta_csv
    excluir = crudo["producto_id"].map(codigo_de).isin(deshabilitados)
    if not excluir.any():
        return ruta_csv
    restante = crudo[~excluir]
    if restante.empty:
        raise ValueError("Todos los productos del archivo están deshabilitados en el catálogo.")
    ruta = carpeta_uploads(empresa) / f"detalle_{ruta_csv.name}"
    restante.to_csv(ruta, index=False)
    return ruta


# --- Flujo completo -----------------------------------------------------------

@dataclass
class ResultadoFlujo:
    ejecucion_id: int
    productos_creados: int
    resultado: dict


def ejecutar_flujo(empresa, ruta_csv, presupuesto=None, horizonte=None):
    """Procesa un CSV de la empresa y guarda sus corridas. Lanza ValueError
    con un mensaje para el usuario si el archivo no se puede procesar."""
    ruta_csv = Path(ruta_csv)
    parametros = {"presupuesto_capital_trabajo": presupuesto, "horizonte_meses": horizonte}

    if not empresa.es_salud:
        resultado = ejecutar_sistema(str(ruta_csv), str(carpeta_resultados(empresa)), **parametros)
        pk = guardar_resultado(resultado, empresa, ruta_csv_origen=ruta_csv)
        return ResultadoFlujo(pk, 0, resultado)

    df = leer_ventas(ruta_csv)
    creados = sincronizar_productos(empresa, df)
    df = filtrar_habilitados(empresa, df)
    if df.empty:
        raise ValueError("Todos los productos del archivo están deshabilitados en el catálogo.")

    # Nivel 1: detalle por presentación, en una subcarpeta para no pisar los
    # archivos (gráficas, CSV exportados) de la corrida consolidada.
    carpeta_detalle = carpeta_resultados(empresa) / "detalle"
    carpeta_detalle.mkdir(parents=True, exist_ok=True)
    resultado_detalle = ejecutar_sistema(str(_csv_detalle(empresa, ruta_csv)), str(carpeta_detalle), **parametros)

    # Nivel 2: consolidado por producto madre.
    ruta_consolidado = carpeta_uploads(empresa) / f"consolidado_{ruta_csv.name}"
    consolidar_por_madre(empresa, df).to_csv(ruta_consolidado, index=False, date_format="%Y-%m-%d")
    resultado = ejecutar_sistema(str(ruta_consolidado), str(carpeta_resultados(empresa)), **parametros)

    # Se guardan juntas (el cálculo, que es lo lento, ya terminó): o quedan
    # las dos corridas o ninguna.
    with transaction.atomic():
        detalle_pk = guardar_resultado(resultado_detalle, empresa, nivel=Ejecucion.DETALLE, ruta_csv_origen=ruta_csv)
        pk = guardar_resultado(resultado, empresa, ejecucion_detalle=detalle_pk, ruta_csv_origen=ruta_csv)
    return ResultadoFlujo(pk, creados, resultado)

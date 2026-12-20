"""
Persistencia del resultado del pipeline (antes app/services/resultados.py
de Flask, con SQL crudo y DataFrame.to_sql). Cada procesamiento de un CSV
crea una Ejecucion nueva con sus tablas hijas; las pantallas leen la más
reciente de la empresa.

Este módulo no sabe nada de archivos en disco (CSV, gráficas, modelo
entrenado): de eso se encarga predicciones/services/almacenamiento.py.

Cambio respecto a Flask: df.to_sql convertía NaN en NULL de forma
implícita; aquí se hace explícito (_registros_para_modelo). Igual que
to_sql, una columna que no existe en la tabla es un error, no se descarta
en silencio.
"""

import math

import pandas as pd
from django.db import transaction

from predicciones.models import (
    Ejecucion,
    MetricaModelo,
    PrediccionBacktest,
    PronosticoFuturo,
    Reorden,
    Segmentacion,
    ValidacionFold,
    ValidacionResumen,
)
from predicciones.services.prediccion.pronostico_futuro import (
    NOMBRES_MES_ES,
    ESTADO_ERROR_NO_DISPONIBLE,
    es_baja_confianza,
    estado_error_del_producto,
)

# Qué clave del dict que arma ejecutar_sistema() va en qué modelo hijo.
TABLAS_RESULTADO = {
    "metricas": MetricaModelo,
    "predicciones": PrediccionBacktest,
    "segmentacion": Segmentacion,
    "pronostico_futuro": PronosticoFuturo,
    "reorder": Reorden,
    "validacion_cruzada_detalle": ValidacionFold,
    "validacion_cruzada_resumen": ValidacionResumen,
}

# Las columnas de "metricas" vienen de evaluar_modelo() con mayúsculas y
# símbolos ("MAPE (%)") porque así se muestran en la tabla comparativa; se
# renombran solo para guardar y se restauran al leer.
RENOMBRES_METRICAS = {
    "Modelo": "modelo", "MAE": "mae", "RMSE": "rmse", "R2": "r2",
    "Mediana Error": "mediana_error", "MAPE (%)": "mape", "WAPE (%)": "wape",
}
RENOMBRES_METRICAS_INVERSO = {v: k for k, v in RENOMBRES_METRICAS.items()}

_CAMPOS_EXCLUIDOS = ("id", "ejecucion")


def _campos_de_datos(modelo):
    """Nombres de las columnas de datos de una tabla hija (sin id ni FK)."""
    return [
        f.name for f in modelo._meta.concrete_fields if f.name not in _CAMPOS_EXCLUIDOS
    ]


def _a_python(valor):
    """NaN / NaT / None -> None; escalares de NumPy -> tipos nativos."""
    if valor is None:
        return None
    if hasattr(valor, "item") and not isinstance(valor, (str, bytes)):
        valor = valor.item()
    if isinstance(valor, float) and math.isnan(valor):
        return None
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass
    return valor


def _registros_para_modelo(df, modelo):
    campos = set(_campos_de_datos(modelo))
    desconocidas = [c for c in df.columns if c not in campos]
    if desconocidas:
        raise ValueError(
            f"Columnas sin equivalente en la tabla {modelo._meta.db_table}: {', '.join(desconocidas)}"
        )
    return [
        {columna: _a_python(valor) for columna, valor in fila.items()}
        for fila in df.to_dict(orient="records")
    ]


def guardar_resultado(resultado, empresa, nivel=Ejecucion.CONSOLIDADO, ejecucion_detalle=None, ruta_csv_origen=""):
    """Guarda el resultado completo de una corrida del pipeline para una
    empresa (instancia o id). Devuelve el id de la ejecución creada.

    nivel / ejecucion_detalle: en el dominio salud la corrida consolidada
    (por producto madre) apunta a la de detalle (por presentación)."""
    with transaction.atomic():
        ejecucion = Ejecucion.objects.create(
            empresa_id=getattr(empresa, "pk", empresa),
            nivel=nivel,
            ejecucion_detalle_id=getattr(ejecucion_detalle, "pk", ejecucion_detalle),
            ruta_csv_origen=str(ruta_csv_origen or ""),
            horizonte_meses=resultado.get("horizonte_meses"),
            presupuesto_capital_trabajo=resultado.get("presupuesto_capital_trabajo"),
            presupuesto_por_producto=resultado.get("presupuesto_por_producto"),
            mape_final=resultado.get("mape_final"),
            wape_final=resultado.get("wape_final"),
            costo_total_pedidos_urgentes=resultado.get("costo_total_pedidos_urgentes"),
            valor_total_inventario=resultado.get("valor_total_inventario"),
            productos_sin_dato_inventario=resultado.get("productos_sin_dato_inventario"),
            productos_en_alerta=resultado.get("productos_en_alerta"),
            features_regresion_lineal=",".join(resultado.get("features_regresion_lineal") or []),
        )

        for clave_resultado, modelo in TABLAS_RESULTADO.items():
            registros = resultado.get(clave_resultado) or []
            if not registros:
                continue
            df = pd.DataFrame(registros)
            if clave_resultado == "metricas":
                df = df.rename(columns=RENOMBRES_METRICAS)
            if "fecha" in df.columns:
                # Timestamp de pandas -> texto, igual que en Flask.
                df["fecha"] = df["fecha"].astype(str)
            modelo.objects.bulk_create(
                [modelo(ejecucion=ejecucion, **fila) for fila in _registros_para_modelo(df, modelo)],
                batch_size=500,
            )

    return ejecucion.pk


def ultima_ejecucion(empresa, nivel=Ejecucion.CONSOLIDADO):
    """Ejecucion más reciente de la empresa en ese nivel, o None."""
    return Ejecucion.objects.de_empresa(empresa).filter(nivel=nivel).order_by("-fecha_corrida", "-id").first()


def cargar_ultima_corrida(empresa, nivel=Ejecucion.CONSOLIDADO):
    """Resultado de la corrida más reciente de una empresa (mismo formato de
    dict que ejecutar_sistema(), sin la clave "archivos"), o None si
    todavía no procesó ningún CSV. Por defecto la consolidada, que es la
    que muestran las pantallas."""
    return cargar_corrida(ultima_ejecucion(empresa, nivel))


def cargar_corrida(ejecucion):
    """Resultado de una Ejecucion concreta (o None si ejecucion es None)."""
    if ejecucion is None:
        return None

    resultado = {
        "horizonte_meses": ejecucion.horizonte_meses,
        "presupuesto_capital_trabajo": ejecucion.presupuesto_capital_trabajo,
        "presupuesto_por_producto": ejecucion.presupuesto_por_producto,
        "mape_final": ejecucion.mape_final,
        "wape_final": ejecucion.wape_final,
        "costo_total_pedidos_urgentes": ejecucion.costo_total_pedidos_urgentes,
        "valor_total_inventario": ejecucion.valor_total_inventario,
        "productos_sin_dato_inventario": ejecucion.productos_sin_dato_inventario,
        "productos_en_alerta": ejecucion.productos_en_alerta,
        "features_regresion_lineal": (
            ejecucion.features_regresion_lineal.split(",")
            if ejecucion.features_regresion_lineal else []
        ),
    }

    for clave_resultado, modelo in TABLAS_RESULTADO.items():
        registros = list(
            modelo.objects.filter(ejecucion=ejecucion).order_by("id").values(*_campos_de_datos(modelo))
        )
        if clave_resultado == "metricas":
            registros = [{RENOMBRES_METRICAS_INVERSO[k]: v for k, v in r.items()} for r in registros]
        resultado[clave_resultado] = registros

    # Vistas derivadas de pronostico_futuro, reconstruidas con la misma
    # lógica que pronostico_futuro.py (no se guardan aparte).
    resultado["meses_pronosticados"] = _meses_ordenados(resultado["pronostico_futuro"])
    resultado["meses_pronosticados_legibles"] = _meses_legibles_ordenados(resultado["pronostico_futuro"])
    resultado["pronostico_pivot"] = _armar_pronostico_pivot(resultado["pronostico_futuro"])

    return resultado


def _mes_por_horizonte(registros_pronostico):
    """{horizonte: 'YYYY-MM'} — todas las filas de un mismo horizonte
    comparten el mismo mes (una por producto)."""
    return {r["horizonte"]: r["mes_pronosticado"] for r in registros_pronostico}


def _meses_ordenados(registros_pronostico):
    por_horizonte = _mes_por_horizonte(registros_pronostico)
    return [por_horizonte[h] for h in sorted(por_horizonte)]


def _meses_legibles_ordenados(registros_pronostico):
    por_horizonte = _mes_por_horizonte(registros_pronostico)
    legibles = []
    for h in sorted(por_horizonte):
        anio, mes = por_horizonte[h].split("-")
        legibles.append(f"{NOMBRES_MES_ES[int(mes)]} {anio}")
    return legibles


def _armar_pronostico_pivot(registros_pronostico):
    por_producto = {}
    for r in registros_pronostico:
        por_producto.setdefault(r["producto_id"], []).append(r)

    pivot = []
    for producto_id, filas in por_producto.items():
        filas_ordenadas = sorted(filas, key=lambda f: f["horizonte"])
        valores_crudos = [f["prediccion_final"] for f in filas_ordenadas]
        # prediccion_min/prediccion_max no existen en ejecuciones guardadas
        # antes de agregar esta funcionalidad (columnas NULL en MySQL) —
        # en ese caso se usa el propio valor puntual como rango (sin
        # ancho), en vez de fallar al sumarlos.
        minimos_crudos = [f.get("prediccion_min") if f.get("prediccion_min") is not None else f["prediccion_final"] for f in filas_ordenadas]
        maximos_crudos = [f.get("prediccion_max") if f.get("prediccion_max") is not None else f["prediccion_final"] for f in filas_ordenadas]
        confianzas_bajas = [es_baja_confianza(v, mn) for v, mn in zip(valores_crudos, minimos_crudos)]
        # Estado del error histórico (ver pronostico_futuro.estado_error_historico).
        # Las ejecuciones guardadas antes de esta columna no lo tienen (NULL): en
        # ese caso no se inventa un estado — queda None y la interfaz no lo muestra.
        estados_error = [f.get("estado_error") for f in filas_ordenadas]
        estado_producto = None if any(e is None for e in estados_error) else estado_error_del_producto(estados_error)
        pivot.append({
            "producto_id": producto_id,
            "nombre_producto": filas_ordenadas[0]["nombre_producto"],
            "categoria": filas_ordenadas[0]["categoria"],
            "estados_error": estados_error,
            "estado_error": estado_producto,
            # D3: ver pronostico_futuro.generar_pronostico_futuro.
            "sin_margen_por_mes": [e == ESTADO_ERROR_NO_DISPONIBLE for e in estados_error],
            "sin_margen": ESTADO_ERROR_NO_DISPONIBLE in estados_error,
            "valores": [round(v) for v in valores_crudos],
            "rangos": [[round(mn), round(mx)] for mn, mx in zip(minimos_crudos, maximos_crudos)],
            "confianzas_bajas": confianzas_bajas,
            "total": round(sum(valores_crudos)),
            "total_min": round(sum(minimos_crudos)),
            "total_max": round(sum(maximos_crudos)),
            "total_baja_confianza": any(confianzas_bajas),
        })
    pivot.sort(key=lambda f: f["total"], reverse=True)
    return pivot

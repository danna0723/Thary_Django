"""
Preparación de datos para las plantillas (funciones puras, sin Django).

En Flask las plantillas Jinja2 resolvían la lógica con ``selectattr``,
``sort``, ``sum`` y ``namespace``. El lenguaje de plantillas de Django no
puede hacerlo, así que aquí se calcula todo en Python y la plantilla solo
imprime. Ninguna función modifica el resultado que recibe ni toca los
cálculos del motor de predicción: solo filtran, ordenan y suman lo que ya
está calculado.
"""

from predicciones.services.prediccion.pronostico_futuro import HORIZONTE_MESES_DEFAULT
from predicciones.services.prediccion.reposicion import DIAS_POR_MES

TOP_GRAFICAS = 10
MAX_EXCLUIDOS_VISIBLES = 20
DIAS_PROXIMOS_PEDIDOS = 90


# --- Utilidades ---------------------------------------------------------

def _clave(valor):
    """Clave de orden como la de ``sort`` de Jinja2: sin distinguir
    mayúsculas en texto. None va primero (nunca rompe la comparación)."""
    if valor is None:
        return (0, 0)
    if isinstance(valor, str):
        return (1, valor.lower())
    return (1, valor)


def _ordenar(filas, atributo, reverse=False):
    return sorted(filas, key=lambda f: _clave(f.get(atributo)), reverse=reverse)


def _en(lista, i):
    """lista[i] o None si la lista no existe o no llega a ese índice."""
    if not lista or i >= len(lista):
        return None
    return lista[i]


def _nombre_o_id(fila):
    return fila.get("nombre_producto") or fila["producto_id"]


# --- Dashboard (pronóstico de demanda) ------------------------------------

def _celdas_mes(fila):
    """Una entrada por mes pronosticado, con las marcas de confianza ya
    resueltas (antes: ``fila.confianzas_bajas[loop.index0]``, etc.)."""
    celdas = []
    for i, valor in enumerate(fila["valores"]):
        rango = _en(fila.get("rangos"), i)
        mostrar_rango = bool(rango) and rango[0] != rango[1]
        estado = _en(fila.get("estados_error"), i)
        celdas.append({
            "idx": i,
            "valor": valor,
            "baja_confianza": bool(_en(fila.get("confianzas_bajas"), i)),
            "sin_margen": bool(_en(fila.get("sin_margen_por_mes"), i)),
            "mostrar_rango": mostrar_rango,
            "rango_min": rango[0] if mostrar_rango else None,
            "rango_max": rango[1] if mostrar_rango else None,
            "sin_error_historico": estado == "no disponible",
            "error_historico_cero": estado == "medido en cero",
        })
    return celdas


def contexto_dashboard(resultado):
    meses = resultado["meses_pronosticados_legibles"]
    pivot = resultado["pronostico_pivot"]

    # Productos que no entraron al pronóstico (historial menor a 4 meses).
    con_pronostico = {p["producto_id"] for p in pivot}
    excluidos = [s for s in resultado.get("segmentacion", []) if s["producto_id"] not in con_pronostico]
    visibles = excluidos[:MAX_EXCLUIDOS_VISIBLES]

    filas = [
        {
            **fila,
            "celdas": _celdas_mes(fila),
            "estado_error_no_disponible": fila.get("estado_error") == "no disponible",
            "mostrar_rango_total": "total_min" in fila and fila["total_min"] != fila.get("total_max"),
        }
        for fila in pivot
    ]

    top_demanda = [
        {"producto": _nombre_o_id(f), "demanda": f["total"]} for f in pivot[:TOP_GRAFICAS]
    ]

    return {
        "r": resultado,
        "total_meses": len(meses),
        "meses": [{"idx": i, "nombre": nombre, "ultimo": i == len(meses) - 1} for i, nombre in enumerate(meses)],
        "filas": filas,
        "top_demanda": top_demanda,
        "productos_excluidos": excluidos,
        "excluidos_nombres": ", ".join(str(p.get("nombre_producto") or p["producto_id"]) for p in visibles),
        "excluidos_restantes": max(0, len(excluidos) - MAX_EXCLUIDOS_VISIBLES),
    }


# --- Presupuesto y costos -------------------------------------------------

def contexto_presupuesto(resultado, pedidos):
    reorder = resultado["reorder"]

    alertas_base = _ordenar([f for f in reorder if f.get("ordenar") == "SI"], "cantidad_sugerida_pedido", reverse=True)

    # "ya_confirmado": el pedido vigente de ese producto (o None).
    alertas = []
    for fila in alertas_base:
        sin_cubrir = fila.get("cantidad_sin_cubrir")
        costo_u = fila.get("costo_unitario")
        alertas.append({
            **fila,
            "ya_confirmado": pedidos.get(str(fila["producto_id"])),
            "costo_sin_cubrir": sin_cubrir * costo_u if sin_cubrir is not None and costo_u is not None else None,
        })

    top_costos = _ordenar(
        [f for f in alertas if f.get("costo_estimado_pedido") is not None],
        "costo_estimado_pedido", reverse=True,
    )
    top_costos_chart = [
        {"label": _nombre_o_id(f), "value": f["costo_estimado_pedido"]} for f in top_costos[:TOP_GRAFICAS]
    ]

    ruptura_alertas = [f for f in alertas if f.get("costo_ruptura_estimado") is not None]
    costo_ruptura_total = sum(f["costo_ruptura_estimado"] for f in ruptura_alertas)

    proximos = _ordenar(
        [
            f for f in reorder
            if f.get("ordenar") == "NO"
            and f.get("dias_para_pedido") is not None
            and f["dias_para_pedido"] <= DIAS_PROXIMOS_PEDIDOS
        ],
        "dias_para_pedido",
    )

    urgentes_sin_presupuesto = [f for f in alertas if f.get("estado_presupuesto") == "sin presupuesto"]
    urgentes_parciales = [f for f in alertas if f.get("estado_presupuesto") == "parcial"]

    # Costo de pedir TODO lo ideal de las alertas con costo conocido.
    costo_ideal_total = sum(
        f["cantidad_ideal_pedido"] * f["costo_unitario"]
        for f in alertas
        if f.get("cantidad_ideal_pedido") is not None and f.get("costo_unitario") is not None
    )

    presupuesto = resultado.get("presupuesto_capital_trabajo")
    return {
        "r": resultado,
        "alertas": alertas,
        "proximos": proximos,
        "top_costos_chart": top_costos_chart,
        "ruptura_alertas": ruptura_alertas,
        "costo_ruptura_total": costo_ruptura_total,
        "n_urgentes_sin_presupuesto": len(urgentes_sin_presupuesto),
        "n_urgentes_parciales": len(urgentes_parciales),
        "costo_ideal_total": costo_ideal_total,
        "mostrar_aviso_presupuesto": bool(presupuesto) and bool(urgentes_sin_presupuesto or urgentes_parciales),
        "dias_proximos": DIAS_PROXIMOS_PEDIDOS,
    }


# --- Inventario -----------------------------------------------------------

def contexto_inventario(resultado):
    reorder = resultado["reorder"]
    total = len(reorder)
    pct_alerta = (resultado["productos_en_alerta"] / total) * 100 if total else 0
    pct_sin_dato = (resultado["productos_sin_dato_inventario"] / total) * 100 if total else 0

    segmentacion = resultado.get("segmentacion", [])
    conteo_abc = {letra: sum(1 for s in segmentacion if s.get("categoria_abc") == letra) for letra in "ABC"}

    top_valor = _ordenar(
        [f for f in reorder if f.get("valor_inventario_actual") is not None],
        "valor_inventario_actual", reverse=True,
    )
    top_valor_chart = [
        {"producto": _nombre_o_id(f), "valor": f["valor_inventario_actual"]} for f in top_valor[:TOP_GRAFICAS]
    ]

    return {
        "r": resultado,
        "total_productos": total,
        "pct_alerta": pct_alerta,
        "pct_sin_dato": pct_sin_dato,
        "abc_datos": [
            {"label": "A (mayor peso en la demanda)", "value": conteo_abc["A"]},
            {"label": "B", "value": conteo_abc["B"]},
            {"label": "C (menor peso)", "value": conteo_abc["C"]},
        ],
        "top_valor_chart": top_valor_chart,
        "filas": _ordenar(reorder, "producto_id"),
    }


# --- Calendario -----------------------------------------------------------

def contexto_calendario(resultado):
    """Fecha en que hay que pedir cada producto, limitada al horizonte
    configurado al subir el archivo (la fecha es una extrapolación lineal
    y más allá del horizonte no tiene respaldo del pronóstico)."""
    horizonte_meses = resultado.get("horizonte_meses") or HORIZONTE_MESES_DEFAULT
    limite_dias = horizonte_meses * DIAS_POR_MES

    eventos = [
        {
            "fecha": fila["fecha_estimada_pedido"],
            "producto_id": fila["producto_id"],
            "nombre_producto": fila.get("nombre_producto"),
            "categoria": fila.get("categoria"),
            "cantidad": fila.get("cantidad_sugerida_pedido"),
            "costo": fila.get("costo_estimado_pedido"),
            "proveedor": fila.get("proveedor_principal"),
            "urgente": fila["ordenar"] == "SI",
        }
        for fila in resultado["reorder"]
        if fila.get("fecha_estimada_pedido") and (fila.get("dias_para_pedido") or 0) <= limite_dias
    ]
    return {
        "r": resultado,
        "eventos": eventos,
        "n_urgentes": sum(1 for e in eventos if e["urgente"]),
        "horizonte_meses": horizonte_meses,
    }


# --- Panel técnico (desarrollo) -------------------------------------------

def contexto_desarrollo(resultado, filas_combinacion, detalle_combinacion):
    """Cifras derivadas de la combinación XGBoost + media móvil (porcentajes
    redondeados y el sentido de las mejoras), ya listas para imprimir."""
    contexto = {
        "r": resultado,
        "filas_combinacion": filas_combinacion,
        "detalle_combinacion": detalle_combinacion,
    }
    if not filas_combinacion:
        return contexto

    d = detalle_combinacion
    mejora_mae = d.get("mejora_mae_pct")
    mejora_rmse = d.get("mejora_rmse_pct")
    contexto.update({
        "peso_xgboost_pct": round(d["peso_xgboost"] * 100, 1),
        "peso_media_movil_pct": round(d["peso_media_movil"] * 100, 1),
        "pesos_por_mes": [
            {"mes": mes, "pct": round(peso * 100, 1)} for mes, peso in d["pesos_por_mes"].items()
        ],
        "mae_hay_dato": mejora_mae is not None,
        "mae_mejora": mejora_mae is not None and mejora_mae > 0,
        "mae_por_encima_pct": round(mejora_mae * -1, 2) if mejora_mae is not None else None,
        "rmse_hay_dato": mejora_rmse is not None,
        "rmse_mejora": mejora_rmse is not None and mejora_rmse > 0,
        "rmse_abs_pct": abs(mejora_rmse) if mejora_rmse is not None else None,
    })
    return contexto

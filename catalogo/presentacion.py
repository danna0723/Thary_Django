"""
Armado del contexto de la pestaña "Pronóstico" del detalle de un producto
madre (pantalla maestro-detalle del catálogo).

Recibe las corridas ya cargadas (dicts de predicciones.services.persistencia
.cargar_corrida): no consulta la base ni conoce cómo se guardan, solo cruza
los códigos del catálogo con las filas del pronóstico.
"""


def _por_codigo(filas, codigos=None):
    return {
        str(f["producto_id"]): f for f in filas
        if codigos is None or str(f["producto_id"]) in codigos
    }


def contexto_pronostico(madre, consolidado, detalle):
    """Pronóstico consolidado de la madre y el de cada uno de sus hijos.

    consolidado: la última corrida consolidada de la empresa (o None).
    detalle: la corrida de detalle enlazada a ella (o None)."""
    hijos = list(madre.productos.all())
    codigos_hijos = {h.codigo for h in hijos}

    fila_madre = reorden_madre = None
    if consolidado is not None:
        fila_madre = _por_codigo(consolidado["pronostico_pivot"]).get(madre.codigo)
        reorden_madre = _por_codigo(consolidado["reorder"]).get(madre.codigo)

    filas_hijos = []
    meses_detalle = []
    grafico = []
    if detalle is not None:
        meses_detalle = detalle["meses_pronosticados_legibles"]
        pivot = _por_codigo(detalle["pronostico_pivot"], codigos_hijos)
        reorden = _por_codigo(detalle["reorder"], codigos_hijos)
        for hijo in hijos:
            filas_hijos.append({"producto": hijo, "pronostico": pivot.get(hijo.codigo), "reorden": reorden.get(hijo.codigo)})
        filas_hijos.sort(key=lambda f: (f["pronostico"] is None, -(f["pronostico"] or {}).get("total", 0)))
        for i, mes in enumerate(meses_detalle):
            punto = {"mes": mes}
            for fila in filas_hijos:
                if fila["pronostico"] is not None:
                    punto[fila["producto"].codigo] = fila["pronostico"]["valores"][i]
            grafico.append(punto)
    else:
        filas_hijos = [{"producto": h, "pronostico": None, "reorden": None} for h in hijos]

    series = [
        {"clave": f["producto"].codigo, "etiqueta": f["producto"].descripcion}
        for f in filas_hijos if f["pronostico"] is not None
    ]
    return {
        "hijos": hijos,
        "consolidado": consolidado,
        "fila_madre": fila_madre,
        "reorden_madre": reorden_madre,
        "meses": consolidado["meses_pronosticados_legibles"] if consolidado else [],
        "detalle": detalle,
        "meses_detalle": meses_detalle,
        "filas_hijos": filas_hijos,
        "grafico": grafico,
        "series": series,
    }

"""
Consultas y reglas del catálogo de productos sanitarios (dominio salud).

Este módulo no conoce el motor de predicción ni las corridas guardadas: solo
lee y escribe ModeloProducto / Producto de una empresa. La orquestación del
pronóstico en dos niveles, que usa estas reglas antes de llamar al motor,
vive en predicciones/services/flujo.py.

El cruce catálogo <-> CSV es Producto.codigo == str(producto_id), con
producto_id tal como lo tipa el motor al leer el CSV (pandas.read_csv), que
es también el valor que se guarda en la base y muestran las pantallas.
"""

import pandas as pd
from django.db.models import Count, Max, Q

from catalogo.models import ModeloProducto, Producto

LARGO_CODIGO = Producto._meta.get_field("codigo").max_length
LARGO_DESCRIPCION = Producto._meta.get_field("descripcion").max_length


def codigo_de(producto_id):
    """Código de catálogo que corresponde a un producto_id del CSV."""
    return str(producto_id)


def sincronizar_productos(empresa, df):
    """Crea como Producto (sin madre) cada código del CSV que la empresa aún
    no tenga en su catálogo. No modifica los existentes. Devuelve cuántos
    creó."""
    nombres = {}
    if "nombre_producto" in df.columns:
        for pid, nombre in df.groupby("producto_id", sort=False)["nombre_producto"].first().items():
            nombres[codigo_de(pid)] = nombre
    codigos = {codigo_de(pid) for pid in df["producto_id"].unique()}
    codigos = {c for c in codigos if c and len(c) <= LARGO_CODIGO}

    existentes = set(
        Producto.objects.de_empresa(empresa).filter(codigo__in=codigos).values_list("codigo", flat=True)
    )
    nuevos = []
    for codigo in sorted(codigos - existentes):
        nombre = nombres.get(codigo)
        descripcion = str(nombre).strip() if nombre is not None and not pd.isna(nombre) else ""
        nuevos.append(Producto(
            empresa=empresa, codigo=codigo,
            descripcion=(descripcion or codigo)[:LARGO_DESCRIPCION],
        ))
    Producto.objects.bulk_create(nuevos, ignore_conflicts=True)
    return len(nuevos)


def codigos_deshabilitados(empresa):
    """Códigos de productos que no entran al pronóstico: deshabilitados o
    cuya madre está deshabilitada."""
    return set(
        Producto.objects.de_empresa(empresa)
        .filter(Q(habilitado=False) | Q(modelo_producto__habilitado=False))
        .values_list("codigo", flat=True)
    )


def mapa_madres(empresa):
    """{codigo_hijo: ModeloProducto} de los productos que tienen madre."""
    productos = Producto.objects.de_empresa(empresa).filter(modelo_producto__isnull=False).select_related("modelo_producto")
    return {p.codigo: p.modelo_producto for p in productos}


def madres_por_codigo(empresa):
    """{codigo: {"id", "descripcion", "n_hijos"}} de los productos madre de la
    empresa, para enlazar sus filas en dashboard / inventario / presupuesto."""
    madres = ModeloProducto.objects.de_empresa(empresa).annotate(n_hijos=Count("productos"))
    return {m.codigo: {"id": m.pk, "descripcion": m.descripcion, "n_hijos": m.n_hijos} for m in madres}


def hay_cambios_sin_recalcular(empresa, fecha_ultima_corrida):
    """True si el catálogo cambió después de fecha_ultima_corrida (la de la
    última corrida consolidada; None si la empresa aún no tiene ninguna).

    La fecha la pasa quien llama, para que el catálogo no dependa de cómo
    se guardan las corridas del pronóstico."""
    if fecha_ultima_corrida is None:
        return False
    fechas = [
        ModeloProducto.objects.de_empresa(empresa).aggregate(m=Max("actualizado"))["m"],
        Producto.objects.de_empresa(empresa).aggregate(m=Max("actualizado"))["m"],
    ]
    return any(f is not None and f > fecha_ultima_corrida for f in fechas)

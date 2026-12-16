"""
Ciclo de pedidos (antes app/services/pedidos.py de Flask). Dos tablas con
roles distintos:
  - Pedido: estado VIGENTE, una fila por producto y empresa. Un segundo
    pedido del mismo producto reemplaza al anterior.
  - PedidoMovimiento: historial, una fila por cada confirmación y cada
    deshacer. Nada se reemplaza ahí.
Ambas escrituras van en la misma transacción.
"""

from django.db import transaction
from django.utils import timezone

from core.models import Pedido, PedidoMovimiento

_FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"


def _fecha_texto(valor):
    return timezone.localtime(valor).strftime(_FORMATO_FECHA) if valor else None


def cargar_pedidos(empresa):
    """Pedidos vigentes de una empresa: {producto_id: {...}}. Vive aparte de
    las ejecuciones del pipeline: subir un CSV nuevo no borra lo pedido."""
    return {
        p.producto_id: {
            "proveedor": p.proveedor,
            "cantidad": p.cantidad,
            "costo": p.costo,
            "usuario": p.usuario,
            "fecha_hora": _fecha_texto(p.fecha_hora),
        }
        for p in Pedido.objects.de_empresa(empresa)
    }


def cargar_movimientos(empresa, producto_id=None):
    """Historial de pedidos de una empresa, del más antiguo al más reciente.
    Si se pasa producto_id, solo los de ese producto."""
    consulta = PedidoMovimiento.objects.de_empresa(empresa)
    if producto_id is not None:
        consulta = consulta.filter(producto_id=str(producto_id))
    return [
        {
            "producto_id": m.producto_id,
            "accion": m.accion,
            "proveedor": m.proveedor,
            "cantidad": m.cantidad,
            "costo": m.costo,
            "usuario": m.usuario,
            "fecha_hora": _fecha_texto(m.fecha_hora),
        }
        for m in consulta.order_by("fecha_hora", "id")
    ]


def registrar_pedido(empresa, producto_id, proveedor, cantidad, costo, usuario):
    """Marca un producto como pedido. Cantidad y costo vienen del análisis
    vigente (no del formulario). Equivale al INSERT ... ON DUPLICATE KEY
    UPDATE de Flask más la fila de historial."""
    empresa_id = getattr(empresa, "pk", empresa)
    producto_id = str(producto_id)
    ahora = timezone.now()
    with transaction.atomic():
        Pedido.objects.update_or_create(
            empresa_id=empresa_id,
            producto_id=producto_id,
            defaults={
                "proveedor": proveedor, "cantidad": cantidad, "costo": costo,
                "usuario": usuario, "fecha_hora": ahora,
            },
        )
        PedidoMovimiento.objects.create(
            empresa_id=empresa_id, producto_id=producto_id, accion=PedidoMovimiento.CONFIRMADO,
            proveedor=proveedor, cantidad=cantidad, costo=costo, usuario=usuario, fecha_hora=ahora,
        )


def quitar_pedido(empresa, producto_id):
    """Deshace la confirmación de un pedido. Queda en el historial como
    "deshecho" con la cantidad y el costo que tenía. Si no había pedido
    vigente (de esta empresa), no hace nada."""
    empresa_id = getattr(empresa, "pk", empresa)
    producto_id = str(producto_id)
    with transaction.atomic():
        vigente = (
            Pedido.objects.select_for_update()
            .filter(empresa_id=empresa_id, producto_id=producto_id)
            .first()
        )
        if vigente is None:
            return
        PedidoMovimiento.objects.create(
            empresa_id=empresa_id, producto_id=producto_id, accion=PedidoMovimiento.DESHECHO,
            proveedor=vigente.proveedor, cantidad=vigente.cantidad, costo=vigente.costo,
            usuario=vigente.usuario, fecha_hora=timezone.now(),
        )
        vigente.delete()

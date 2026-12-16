"""Nombre de la empresa (antes app/services/perfil_empresa.py de Flask)."""

from core.models import Empresa


def cargar_nombre_empresa(empresa):
    """Nombre que el admin le puso a su empresa, o None si aún no lo
    ingresó. Acepta instancia de Empresa o su id."""
    if empresa is None:
        return None
    if isinstance(empresa, Empresa):
        return empresa.nombre_empresa
    return Empresa.objects.filter(pk=empresa).values_list("nombre_empresa", flat=True).first()


def guardar_nombre_empresa(empresa, nombre_empresa):
    """Guarda (o actualiza) el nombre de la empresa. Un nombre vacío no
    borra el que ya había."""
    nombre_empresa = (nombre_empresa or "").strip()
    if not nombre_empresa:
        return
    pk = empresa.pk if isinstance(empresa, Empresa) else empresa
    Empresa.objects.filter(pk=pk).update(nombre_empresa=nombre_empresa)
    if isinstance(empresa, Empresa):
        empresa.nombre_empresa = nombre_empresa

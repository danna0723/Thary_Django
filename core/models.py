"""
Modelos comunes del sistema multiempresa.

Equivalen a las tablas "empresas", "actividad", "pedidos" y
"pedidos_movimientos" que Flask creaba con SQL crudo en
app/services/db.py.

Aislamiento: todo dato que pertenece a una empresa hereda de
EmpresaScopedModel, que agrega la FK "empresa" y el método
.de_empresa(empresa) en el manager. Las vistas y servicios filtran
siempre por la empresa del usuario logueado, nunca por un id que llegue
del cliente.
"""

import uuid

from django.db import models


class Empresa(models.Model):
    """Un inventario independiente. Cada admin que se registra crea la suya
    (ver usuarios.services.crear_usuario)."""

    # Flask usaba uuid4().hex (VARCHAR(32)). Aquí es un UUID nativo; la
    # carpeta en disco se nombra con .hex para conservar el mismo formato.
    # Sector de la empresa. En "salud" se habilita el catálogo de productos
    # sanitarios (madre/hijo) y el pronóstico en dos niveles.
    SALUD = "salud"
    COMERCIAL = "comercial"
    GENERAL = "general"
    DOMINIOS = [(SALUD, "Salud"), (COMERCIAL, "Comercial"), (GENERAL, "General")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nombre_empresa = models.CharField(max_length=120, null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    dominio = models.CharField(max_length=20, choices=DOMINIOS, default=GENERAL)

    class Meta:
        db_table = "empresas"
        verbose_name = "empresa"
        verbose_name_plural = "empresas"

    def __str__(self):
        return self.nombre_empresa or self.id.hex

    @property
    def carpeta(self):
        """Nombre de la subcarpeta de esta empresa en UPLOADS_DIR y
        RESULTADOS_DIR (32 caracteres hexadecimales, como en Flask)."""
        return self.id.hex

    @property
    def es_salud(self):
        return self.dominio == self.SALUD


class EmpresaQuerySet(models.QuerySet):
    def de_empresa(self, empresa):
        """Filtra por empresa. Acepta una instancia de Empresa o su id."""
        return self.filter(empresa=empresa)


class EmpresaScopedModel(models.Model):
    """Base abstracta para todo dato que pertenece a una sola empresa."""

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT)

    objects = EmpresaQuerySet.as_manager()

    class Meta:
        abstract = True


class Actividad(EmpresaScopedModel):
    """Bitácora: qué usuario hizo qué y cuándo (subir CSV, confirmar o
    deshacer un pedido, crear una cuenta). username y nombre_usuario se
    guardan desnormalizados, como en Flask, para no depender de que el
    usuario siga existiendo."""

    username = models.CharField(max_length=80)
    nombre_usuario = models.CharField(max_length=120)
    tipo = models.CharField(max_length=30)
    descripcion = models.CharField(max_length=300)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "actividad"
        ordering = ["-fecha", "-id"]
        verbose_name = "actividad"
        verbose_name_plural = "actividad"

    def __str__(self):
        return f"{self.username}: {self.tipo}"


class Pedido(EmpresaScopedModel):
    """Estado VIGENTE de un pedido: una fila por producto y empresa. Un
    segundo pedido del mismo producto reemplaza al anterior aquí; el
    historial completo vive en PedidoMovimiento."""

    producto_id = models.CharField(max_length=64)
    proveedor = models.CharField(max_length=160, null=True, blank=True)
    cantidad = models.FloatField(null=True, blank=True)
    costo = models.FloatField(null=True, blank=True)
    usuario = models.CharField(max_length=120, null=True, blank=True)
    fecha_hora = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "pedidos"
        constraints = [
            models.UniqueConstraint(fields=["empresa", "producto_id"], name="uq_pedido_producto"),
        ]

    def __str__(self):
        return f"{self.producto_id} ({self.proveedor})"


class PedidoMovimiento(EmpresaScopedModel):
    """Historial de pedidos: una fila por cada confirmación o deshacer.
    Nada se reemplaza aquí."""

    CONFIRMADO = "confirmado"
    DESHECHO = "deshecho"
    ACCIONES = [(CONFIRMADO, "Confirmado"), (DESHECHO, "Deshecho")]

    producto_id = models.CharField(max_length=64)
    accion = models.CharField(max_length=10, choices=ACCIONES)
    proveedor = models.CharField(max_length=160, null=True, blank=True)
    cantidad = models.FloatField(null=True, blank=True)
    costo = models.FloatField(null=True, blank=True)
    usuario = models.CharField(max_length=120, null=True, blank=True)
    fecha_hora = models.DateTimeField()

    class Meta:
        db_table = "pedidos_movimientos"
        indexes = [
            models.Index(
                fields=["empresa", "producto_id", "fecha_hora"],
                name="ix_movimiento_empresa_prod",
            ),
        ]

    def __str__(self):
        return f"{self.producto_id}: {self.accion}"

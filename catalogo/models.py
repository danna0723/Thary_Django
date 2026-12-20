"""
Catálogo de productos sanitarios (dominio salud).

Un producto madre (ModeloProducto, p. ej. ACETAMINOFEN) agrupa varias
presentaciones (Producto, p. ej. ACETAMINOFEN DOLEX). Producto.codigo es la
clave de cruce con el producto_id del CSV de ventas.

Las tablas conservan sus nombres ("modelos_producto" y "productos"): se
crearon primero dentro de la app predicciones y se trasladaron aquí sin
cambiar el esquema.

Aislamiento: ambos modelos heredan de EmpresaScopedModel y se consultan
siempre con .de_empresa(empresa).
"""

from django.db import models

from core.models import EmpresaScopedModel


class ModeloProducto(EmpresaScopedModel):
    """Producto madre (p. ej. ACETAMINOFEN) que agrupa varias presentaciones."""

    MEDICAMENTO = "medicamento"
    DISPOSITIVO_MEDICO = "dispositivo_medico"
    TIPOS = [(MEDICAMENTO, "Medicamento"), (DISPOSITIVO_MEDICO, "Dispositivo médico")]

    UMB = [
        ("tableta", "Tableta"), ("bolsa", "Bolsa"), ("frasco", "Frasco"), ("capsula", "Cápsula"),
        ("ampolla", "Ampolla"), ("unidad", "Unidad"), ("otro", "Otro"),
    ]

    codigo = models.CharField(max_length=64)
    descripcion = models.CharField(max_length=200)
    tipo = models.CharField(max_length=20, choices=TIPOS, default=MEDICAMENTO)
    habilitado = models.BooleanField(default=True)
    umb = models.CharField("unidad de medida base", max_length=10, choices=UMB, default="unidad")
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "modelos_producto"
        ordering = ["codigo"]
        verbose_name = "producto madre"
        verbose_name_plural = "productos madre"
        constraints = [
            models.UniqueConstraint(fields=["empresa", "codigo"], name="uq_modelo_producto_codigo"),
        ]

    def __str__(self):
        return f"{self.codigo} — {self.descripcion}"


class Producto(EmpresaScopedModel):
    """Presentación concreta (producto hijo, p. ej. ACETAMINOFEN DOLEX).
    codigo es la clave de cruce con el producto_id del CSV."""

    modelo_producto = models.ForeignKey(
        ModeloProducto, null=True, blank=True, on_delete=models.SET_NULL, related_name="productos",
    )
    codigo = models.CharField(max_length=64)
    descripcion = models.CharField(max_length=200)
    cum = models.CharField("CUM", max_length=64, blank=True)
    unidad_medida = models.CharField(max_length=60, blank=True)
    ium = models.CharField("IUM", max_length=64, blank=True)
    registro_sanitario = models.CharField(max_length=80, blank=True)
    habilitado = models.BooleanField(default=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "productos"
        ordering = ["codigo"]
        verbose_name = "producto"
        verbose_name_plural = "productos"
        constraints = [
            models.UniqueConstraint(fields=["empresa", "codigo"], name="uq_producto_codigo"),
        ]

    def __str__(self):
        return f"{self.codigo} — {self.descripcion}"

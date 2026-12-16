"""
Usuario del sistema (tabla "usuarios" de Flask, app/services/db.py).

Cada usuario pertenece a una sola empresa y tiene un rol de negocio:
- "admin": sube los CSV, ve el panel técnico y gestiona las cuentas de
  su empresa.
- "empleado": ve demanda, inventario y presupuesto, y confirma pedidos.

El rol de negocio es independiente de is_staff / is_superuser de Django
(que solo sirven para el panel /admin/ de Django).
"""

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

from core.models import Empresa


class Usuario(AbstractUser):
    ADMIN = "admin"
    EMPLEADO = "empleado"
    ROLES = [(ADMIN, "Administrador"), (EMPLEADO, "Empleado")]

    nombre = models.CharField(max_length=120)
    email = models.EmailField(max_length=160, unique=True)
    rol = models.CharField(max_length=10, choices=ROLES, default=EMPLEADO)
    # NOT NULL en Flask. Aquí admite NULL solo para las cuentas creadas con
    # "createsuperuser" (panel /admin/ de Django); toda cuenta del sistema
    # se crea con usuarios.services.crear_usuario, que siempre asigna una.
    # Un usuario sin empresa no ve datos de ninguna (los filtros por
    # empresa=None no devuelven filas).
    empresa = models.ForeignKey(
        Empresa, on_delete=models.PROTECT, related_name="usuarios", null=True, blank=True
    )

    REQUIRED_FIELDS = ["email"]

    class Meta:
        db_table = "usuarios"
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        # Flask comparaba usuario y email en minúsculas (LOWER(...)): no
        # puede haber "Ana" y "ana" como cuentas distintas.
        constraints = [
            models.UniqueConstraint(Lower("username"), name="uq_usuario_username_ci"),
            models.UniqueConstraint(Lower("email"), name="uq_usuario_email_ci"),
        ]

    def __str__(self):
        return f"{self.nombre or self.username} ({self.rol})"

    @property
    def es_admin(self):
        return self.rol == self.ADMIN

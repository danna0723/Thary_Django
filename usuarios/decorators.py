"""
Compatibilidad: los decoradores de acceso viven en core/permisos.py.

Se reexporta admin_required para que los imports existentes
(from usuarios.decorators import admin_required) sigan funcionando. El
código nuevo debe importar desde core.permisos.
"""

from core.permisos import admin_required

__all__ = ["admin_required"]

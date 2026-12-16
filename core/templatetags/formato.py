"""
Filtros de plantilla que reemplazan los de Jinja2 del sistema Flask
(`moneda` de app/__init__.py y los accesos tipo ``fila["Mediana Error"]``).

Uso:  {% load formato %}
"""

from django import template

register = template.Library()

SIN_DATO = "—"


@register.filter
def moneda(valor):
    """Pesos colombianos: separador de miles con punto y sin decimales
    (1234567 -> "1.234.567"), igual que formato_moneda de Flask. Con None
    o un valor no numérico devuelve cadena vacía en vez de romper la página."""
    if valor is None or valor == "":
        return ""
    try:
        return "{:,.0f}".format(float(valor)).replace(",", ".")
    except (TypeError, ValueError):
        return ""


@register.filter
def fmt2(valor):
    """Formato "%.2f" (siempre con punto decimal, sin depender del idioma
    activo: el resultado es texto). None -> "—", como hacía la plantilla de
    Flask con ``... if x is not none else "—"``."""
    if valor is None or valor == "":
        return SIN_DATO
    try:
        return "%.2f" % float(valor)
    except (TypeError, ValueError):
        return valor


@register.filter
def item(contenedor, clave):
    """Acceso seguro a ``contenedor[clave]``.

    - Diccionarios: sirve con claves con espacios o símbolos ("Mediana Error",
      "MAPE (%)"), que la sintaxis ``a.b`` de Django no puede expresar.
    - Listas/tuplas: la clave es un índice (admite texto numérico, "0").
    Si la clave o el índice no existen devuelve None (nunca lanza error).
    """
    if contenedor is None:
        return None
    if isinstance(contenedor, (list, tuple)):
        try:
            return contenedor[int(clave)]
        except (TypeError, ValueError, IndexError):
            return None
    try:
        return contenedor[clave]
    except (KeyError, IndexError, TypeError):
        return None

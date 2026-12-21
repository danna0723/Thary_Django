"""
Formulario de subida del CSV de ventas (POST /procesar).

Concentra la validación que antes hacía la vista a mano, con los mismos
mensajes y el mismo comportamiento:
  - archivo: obligatorio, extensión .csv y como máximo settings.MAX_UPLOAD_MB
    (se lee en cada validación, no al importar, para poder ajustarlo).
  - presupuesto y horizonte_meses: opcionales. Vacíos o inválidos NO bloquean
    la subida: quedan en None y el pipeline usa su valor por defecto.
"""

from django import forms
from django.conf import settings

EXTENSIONES_PERMITIDAS = {"csv"}

MENSAJE_SIN_ARCHIVO = "Debes seleccionar un archivo CSV antes de continuar."
MENSAJE_EXTENSION = "El archivo debe tener extensión .csv"


def extension_permitida(nombre_archivo):
    return "." in nombre_archivo and nombre_archivo.rsplit(".", 1)[1].lower() in EXTENSIONES_PERMITIDAS


def mensaje_tamano():
    return f"El archivo supera el límite de {settings.MAX_UPLOAD_MB} MB. Sube un CSV más pequeño."


class SubidaCSVForm(forms.Form):
    # El orden de los campos fija qué error se muestra primero: el del archivo.
    archivo = forms.FileField(
        # Un CSV vacío no se rechaza aquí: llega al pipeline, que responde con
        # su propio mensaje (igual que antes de existir este formulario).
        allow_empty_file=True,
        error_messages={
            "required": MENSAJE_SIN_ARCHIVO,
            "invalid": MENSAJE_SIN_ARCHIVO,
            "missing": MENSAJE_SIN_ARCHIVO,
        },
    )
    presupuesto = forms.CharField(required=False)
    horizonte_meses = forms.CharField(required=False)

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        if not archivo.name:
            raise forms.ValidationError(MENSAJE_SIN_ARCHIVO)
        if not extension_permitida(archivo.name):
            raise forms.ValidationError(MENSAJE_EXTENSION)
        if archivo.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(mensaje_tamano())
        return archivo

    def clean_presupuesto(self):
        """Número positivo o None (vacío, texto, cero o negativo)."""
        texto = (self.cleaned_data.get("presupuesto") or "").strip()
        if not texto:
            return None
        try:
            valor = float(texto)
        except ValueError:
            return None
        return valor if valor > 0 else None

    def clean_horizonte_meses(self):
        """Entero o None (vacío o texto no numérico)."""
        texto = (self.cleaned_data.get("horizonte_meses") or "").strip()
        if not texto:
            return None
        try:
            return int(texto)
        except ValueError:
            return None

    def primer_error(self):
        """El primer mensaje de error, para mostrarlo con messages.error."""
        for errores in self.errors.values():
            if errores:
                return errores[0]
        return MENSAJE_SIN_ARCHIVO

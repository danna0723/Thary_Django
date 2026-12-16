"""Almacenamiento de estáticos para producción (DEBUG=False)."""

from django.contrib.staticfiles.storage import ManifestStaticFilesStorage


class ManifestStaticFilesStorageTolerante(ManifestStaticFilesStorage):
    """ManifestStaticFilesStorage (nombres con hash) que no aborta si un CSS
    de terceros apunta a un archivo que no existe.

    Las hojas de vendor/ (modular-admin, material-kit-pro) traen url(...)
    a imágenes que no vienen en el paquete (p. ej. assets/screenful/logo.png);
    con el almacenamiento estricto, collectstatic fallaba por ellas. Aquí
    esa referencia se deja tal cual (el navegador recibirá un 404 de una
    imagen decorativa que ya fallaba en Flask) y el resto se procesa normal.
    Las plantillas siguen siendo estrictas: {% static %} de un archivo
    inexistente sí falla.
    """

    def hashed_name(self, name, content=None, filename=None):
        try:
            return super().hashed_name(name, content, filename)
        except ValueError:
            if name.startswith("vendor/"):
                return name
            raise

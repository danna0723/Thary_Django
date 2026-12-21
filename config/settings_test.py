"""
Configuración para la suite de pruebas (pytest-django, ver pytest.ini).

Parte de config.settings y solo cambia lo que hace las pruebas rápidas,
aisladas y reproducibles en cualquier máquina:
  - SQLite en memoria: no hace falta MySQL ni se toca db.sqlite3.
  - MEDIA_ROOT en una carpeta temporal propia de cada corrida: los CSV
    subidos y los resultados del pipeline nunca caen en media/ del proyecto.
  - LocMemCache: el límite de intentos (django-ratelimit) funciona igual que
    en desarrollo y conftest.py la vacía entre pruebas.
  - StaticFilesStorage simple: las plantillas no exigen collectstatic.
  - MD5PasswordHasher: PBKDF2 hace lentísimas las pruebas que crean usuarios.
  - SECRET_KEY fija: nunca depende del entorno de quien corre las pruebas.
  - Sin ajustes HTTPS de producción: config.settings los activa cuando
    DEBUG=False (que es el valor por defecto si no hay .env, como en CI). El
    cliente de pruebas habla HTTP, así que la redirección a HTTPS y las
    cookies seguras romperían las peticiones. Se desactivan siempre, haya o
    no .env, para que la suite dé el mismo resultado en cualquier máquina.
"""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# config.settings exige SECRET_KEY por entorno si DJANGO_DEBUG=False; se fija
# antes de importarlo para que las pruebas no dependan de esa variable.
os.environ.setdefault("SECRET_KEY", "clave-fija-solo-para-pruebas")

from config.settings import *  # noqa: E402,F401,F403
from config.settings import STORAGES  # noqa: E402

SECRET_KEY = "clave-fija-solo-para-pruebas"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Carpeta temporal por corrida, borrada al terminar el proceso. Cada prueba
# que escribe archivos usa además la fixture media_tmp (tmp_path propio).
MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="thary_test_media_"))
UPLOADS_DIR = MEDIA_ROOT / "uploads"
RESULTADOS_DIR = MEDIA_ROOT / "resultados"
atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "thary-tests",
    }
}
# Misma decisión que en desarrollo sin Redis (ver config/settings.py).
SILENCED_SYSTEM_CHECKS = ["django_ratelimit.E003", "django_ratelimit.W001"]

STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# El asistente queda apagado (como en Flask) aunque el entorno lo active:
# config/urls.py decide al importarse si enruta /asistente/mensaje.
ASISTENTE_HABILITADO = False

# Ajustes HTTPS de producción (ver config/settings.py) apagados: el cliente
# de pruebas usa HTTP y no pasa por un proxy.
SECURE_PROXY_SSL_HEADER = None
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

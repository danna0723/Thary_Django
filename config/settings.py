"""
Configuración del proyecto Django (migración del sistema Flask de
predicción de demanda e inventario).

Todo lo sensible o dependiente de la instalación (clave secreta, base de
datos, hosts) se lee de variables de entorno, igual que en Flask
(app/__init__.py y app/services/db.py): nunca queda escrito en el código.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(nombre, por_defecto=False):
    valor = os.environ.get(nombre)
    if valor is None:
        return por_defecto
    return valor.strip().lower() in ("1", "true", "si", "sí", "yes", "on")


# --- Seguridad básica ---------------------------------------------------

DEBUG = _env_bool("DJANGO_DEBUG", True)

# La sesión firma quién es el usuario y a qué empresa pertenece: quien
# conozca esta clave puede fabricar sesiones. En producción (DEBUG=False)
# es obligatoria por entorno; solo en desarrollo local se usa una clave
# fija conocida, igual que hacía run.py en Flask.
SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "Falta la variable de entorno SECRET_KEY. Genera una con: "
            "python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    SECRET_KEY = "clave-solo-para-desarrollo-local"

ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]


# --- Aplicaciones -------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_ratelimit",
    "core",
    "usuarios",
    "catalogo",
    "predicciones",
    "asistente",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.globales",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Base de datos ------------------------------------------------------
# Mismas variables que usaba Flask (app/services/db.py). Si DB_HOST está
# definido se usa MySQL; si no, SQLite local para desarrollo. Los tests
# usan SQLite en memoria (config/settings_test.py, fase 5).

if os.environ.get("DB_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "HOST": os.environ["DB_HOST"],
            "PORT": os.environ.get("DB_PORT", "3307"),
            "USER": os.environ.get("DB_USER", "thary_app"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "NAME": os.environ.get("DB_NAME", "sistema_inventario"),
            "OPTIONS": {"charset": "utf8mb4"},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }


# --- Autenticación ------------------------------------------------------

AUTH_USER_MODEL = "usuarios.Usuario"

# Se puede iniciar sesión con nombre de usuario o con email, sin importar
# mayúsculas (como verificar_credenciales en Flask).
AUTHENTICATION_BACKENDS = ["usuarios.backends.UsernameOEmailBackend"]

# Flask solo exigía 6 caracteres mínimos (app/services/auth.py); se
# mantiene la misma regla para no cambiar el comportamiento del registro.
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 6},
    },
]

LOGIN_URL = "usuarios:login"
LOGIN_REDIRECT_URL = "core:inicio"


# --- Internacionalización -----------------------------------------------

LANGUAGE_CODE = "es-co"
TIME_ZONE = "America/Bogota"
USE_I18N = True
USE_TZ = True


# --- Archivos estáticos y de empresa ------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# En producción (DEBUG=False) los estáticos llevan hash en el nombre
# (style.abc123.css) para que el navegador no use versiones viejas en caché;
# requiere haber corrido collectstatic. En desarrollo se sirven tal cual.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "core.storage.ManifestStaticFilesStorageTolerante"
        ),
    },
}

# Archivos de cada empresa (CSV subidos y artefactos del pipeline). Una
# subcarpeta por empresa, con el UUID en hexadecimal (mismo formato de 32
# caracteres que usaba Flask en app/uploads/ y app/resultados/). MEDIA_URL
# no se sirve públicamente: las descargas pasan por vistas con login.
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "media/"
UPLOADS_DIR = MEDIA_ROOT / "uploads"
RESULTADOS_DIR = MEDIA_ROOT / "resultados"

# Límite de tamaño del CSV subido (Flask: MAX_CONTENT_LENGTH = 10 MB).
MAX_UPLOAD_MB = 10


# --- Caché y límite de intentos (django-ratelimit) ----------------------
# django-ratelimit necesita una caché con incremento atómico.
# - Con REDIS_URL definido: RedisCache de Django, compartida entre todos los
#   procesos del servidor (el límite por IP es global con varios workers).
#   Requiere el paquete "redis" instalado en ese entorno.
# - Sin REDIS_URL: caché en memoria del proceso, el mismo comportamiento que
#   tenía flask-limiter en Flask (app/extensions.py). El límite solo es
#   global si el servidor corre con un único proceso (gunicorn --workers 1,
#   como en el Procfile de Flask). django-ratelimit lo marca como error
#   (E003, "no es una caché compartida"); se silencia solo en este modo,
#   porque es una decisión consciente y equivalente a la de Flask.

REDIS_URL = os.environ.get("REDIS_URL")
SILENCED_SYSTEM_CHECKS = []

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
    # El RedisCache integrado de Django sí es atómico, pero django-ratelimit
    # solo reconoce como "oficial" el de django-redis (aviso W001).
    SILENCED_SYSTEM_CHECKS += ["django_ratelimit.W001"]
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "thary-ratelimit",
        }
    }
    SILENCED_SYSTEM_CHECKS += ["django_ratelimit.E003", "django_ratelimit.W001"]


# --- Asistente (Ollama) -------------------------------------------------
# Desactivado, igual que en Flask (blueprint comentado en app/__init__.py).

ASISTENTE_HABILITADO = _env_bool("ASISTENTE_HABILITADO", False)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")


# --- Registro de errores (logging) ---------------------------------------
# Los errores no previstos de las vistas (logger.exception) se escriben en
# la consola del servidor con su traza completa; al usuario solo se le
# muestra un mensaje genérico. Los loggers de Django conservan su
# configuración por defecto (disable_existing_loggers=False).

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "consola": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "loggers": {
        app: {"handlers": ["consola"], "level": "INFO"}
        for app in ("core", "usuarios", "catalogo", "predicciones", "asistente")
    },
}


# --- Correo -------------------------------------------------------------

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Thary: predicción de demanda e inventario (Django)

Sistema multiempresa para pronosticar la demanda mensual por producto,
calcular puntos de reorden y presupuesto de reposición, y registrar pedidos.
Es la migración a Django del sistema Flask de la tesis; el motor de
predicción (Pandas, scikit-learn, statsmodels, XGBoost) se trasladó sin
cambios.

## Estructura

| Carpeta | Contenido |
|---|---|
| `config/` | `settings.py` (por variables de entorno), `settings_test.py` (pruebas), `urls.py` |
| `core/` | `Empresa`, `EmpresaScopedModel` (aislamiento por empresa), bitácora, pedidos, `permisos.py` (decoradores de acceso), filtros de plantilla |
| `usuarios/` | Usuario con rol (`admin` / `empleado`), login por usuario o email, registro y alta de cuentas |
| `catalogo/` | Catálogo de productos sanitarios (dominio salud): productos madre e hijos, CRUD y detalle |
| `predicciones/` | Subida del CSV, pantallas (dashboard, inventario, presupuesto, calendario, pedidos), persistencia de corridas y `services/flujo.py` (pronóstico en dos niveles) |
| `asistente/` | Asistente con Ollama local (desactivado por defecto) |
| `templates/`, `static/` | Plantillas por app y archivos estáticos (`static/vendor/` = librerías de terceros) |

Dependencias de modelos y servicios: `predicciones` → `catalogo` → `core` y
`usuarios` → `core`. Solo algunas vistas cruzan hacia `predicciones` (la
pestaña de pronóstico y el recálculo del catálogo, y la pantalla de inicio).

### Motor de predicción protegido

`predicciones/services/prediccion/` y `predicciones/services/sistema_prediccion.py`
contienen el motor matemático validado de la tesis. **No se modifican.** La
prueba `predicciones/tests/test_golden_flask.py` compara su salida con la del
proyecto Flask original. Cualquier preparación de datos (por ejemplo, el
catálogo) se hace antes de llamarlo, en `predicciones/services/flujo.py`.

## Instalación local (Windows / PowerShell)

Requiere Python 3.12.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
Copy-Item .env.example .env            # DJANGO_DEBUG=True para desarrollo
pip install -r requirements-dev.txt     # producción: requirements.txt
python manage.py migrate
python manage.py runserver
```

Luego abre <http://127.0.0.1:8000/registro> para crear la primera cuenta
(administrador de una empresa nueva). `python manage.py createsuperuser`
solo da acceso al panel `/admin/` de Django: una cuenta así no tiene empresa
y no ve datos de negocio.

### Variables de entorno

Todas están documentadas en [`.env.example`](.env.example). `config/settings.py`
carga el archivo `.env` de la raíz con `python-dotenv` (`override=False`): una
variable ya definida en la terminal o en el servidor siempre manda sobre la
del `.env`.

`DJANGO_DEBUG` vale **False** si no se define. Para desarrollo hace falta un
`.env` con al menos:

```dotenv
DJANGO_DEBUG=True
SECRET_KEY=una-clave-de-desarrollo
```

Para crearlo desde la plantilla: `Copy-Item .env.example .env` y editar los
valores. Sin `.env` (y sin variables en el entorno), `runserver` falla pidiendo
`SECRET_KEY`, porque arranca en modo producción.

### Producción (Railway u otro proxy HTTPS)

Variables mínimas en el panel del servidor:

| Variable | Valor |
|---|---|
| `DJANGO_DEBUG` | `False` (o no definirla) |
| `SECRET_KEY` | clave propia: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DJANGO_ALLOWED_HOSTS` | dominio real, p. ej. `thary.up.railway.app` |
| `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` | datos de MySQL |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` | servidor SMTP |
| `DEFAULT_FROM_EMAIL` | remitente de los correos |

Con `DJANGO_DEBUG=False`, `settings.py` activa:

- `SECURE_PROXY_SSL_HEADER` (confía en `X-Forwarded-Proto` del proxy) y
  redirección a HTTPS (`DJANGO_SECURE_SSL_REDIRECT`, por defecto `True`).
- Cookies de sesión y CSRF solo por HTTPS (`DJANGO_COOKIES_SEGURAS`, por
  defecto `True`).
- HSTS (`DJANGO_SECURE_HSTS_SECONDS`, por defecto `3600`; subirlo a
  `31536000` cuando el HTTPS del dominio esté confirmado).
- Correo por SMTP con las variables `EMAIL_*` (en desarrollo se imprime en la
  consola).

Para probar el modo producción en local sin HTTPS:

```powershell
$env:DJANGO_DEBUG="False"; $env:DJANGO_SECURE_SSL_REDIRECT="False"; $env:DJANGO_COOKIES_SEGURAS="False"
python manage.py collectstatic --noinput
python manage.py runserver --insecure   # --insecure: sirve los estáticos sin DEBUG
```

Revisión de despliegue (con las variables de producción definidas):

```powershell
python manage.py check --deploy
```

### Límites de tasa

| Ruta | Límite | Clave |
|---|---|---|
| `/login`, `/registro` | 10 por minuto | IP |
| `/procesar` (subir CSV) | 5 por minuto | usuario |
| `/catalogo/recalcular/` | 5 por minuto | usuario |
| `/asistente/mensaje` (si está habilitado) | 20 por minuto | usuario |

Al pasarse, la respuesta es `429` con `Retry-After: 60`. Con varios procesos
del servidor hace falta `REDIS_URL` para que el límite sea global.

## Pruebas

```powershell
pytest -q                    # suite completa (SQLite en memoria, media temporal)
pytest -q -m "not golden"    # sin la comparación con Flask (más rápida)
pytest -q catalogo           # una sola app
```

Las pruebas usan `config/settings_test.py` (ver `pytest.ini`) y nunca tocan
`db.sqlite3` ni `media/`. La prueba golden necesita el proyecto Flask en
`FLASK_PROJECT_DIR`; si no lo encuentra, se omite.

Antes de dar por terminado un cambio:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
pytest -q
```

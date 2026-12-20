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
pip install -r requirements-dev.txt     # producción: requirements.txt
python manage.py migrate
python manage.py runserver
```

Luego abre <http://127.0.0.1:8000/registro> para crear la primera cuenta
(administrador de una empresa nueva). `python manage.py createsuperuser`
solo da acceso al panel `/admin/` de Django: una cuenta así no tiene empresa
y no ve datos de negocio.

### Variables de entorno

Todas están documentadas en [`.env.example`](.env.example). Sin ninguna
definida, el proyecto arranca en modo desarrollo con SQLite. `settings.py`
no lee `.env` automáticamente; para cargarlo en la sesión de PowerShell:

```powershell
Copy-Item .env.example .env   # y edita los valores
Get-Content .env | Where-Object { $_ -match '^\s*[^#\s][^=]*=' } | ForEach-Object {
    $nombre, $valor = $_ -split '=', 2
    Set-Item -Path "env:$($nombre.Trim())" -Value $valor.Trim()
}
```

En producción: `DJANGO_DEBUG=False`, `SECRET_KEY` propia y
`DJANGO_ALLOWED_HOSTS` con el dominio real; para MySQL, `DB_HOST` y el resto
de `DB_*`.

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

# Contexto y reglas de migración (Flask -> Django)

- **Proyecto origen (Flask, solo lectura):** `C:\Users\Home\Desktop\proyecto_tesis\sistema_prediccion_inventario`
  - No modificar, eliminar ni crear archivos dentro de esta carpeta.
- **Proyecto destino (Django):** `C:\Users\Home\Desktop\thary_django`
  - Configuración principal en `config/` y aplicaciones en `core`, `usuarios`, `predicciones` y `asistente`.

## Reglas técnicas obligatorias
1. **Motor de predicción intacto:** Traslada la lógica matemática, de features, Pandas y XGBoost de `app/services/prediccion/` hacia `predicciones/services/` sin alterar los cálculos ni los modelos validados.
2. **Almacenamiento aislado por empresa:** Reemplaza `app/uploads/` y `app/resultados/` por `settings.UPLOADS_DIR` y `settings.RESULTADOS_DIR` dentro de `MEDIA_ROOT`, manteniendo carpetas separadas por UUID de empresa.
3. **Seguridad y límites de tasa:** Implementa aislamiento multi-empresa en los modelos ORM y vistas (`@login_required`), y reemplaza `flask-limiter` por `django-ratelimit`.
4. **Plantillas y frontend:** Adapta Jinja2 a Django Template Language (`{% load static %}`, `{% static %}`, `{% url %}`, `{% csrf_token %}`) y envía el token CSRF en las peticiones `fetch` de JavaScript.
5. **Criterio de terminado por fase:** Antes de dar por concluida cualquier fase, ejecuta `python manage.py check` (y `pytest` cuando aplique) y corrige cualquier error detectado.
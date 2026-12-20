from django.contrib import admin

from predicciones.models import Ejecucion


@admin.register(Ejecucion)
class EjecucionAdmin(admin.ModelAdmin):
    list_display = ("id", "empresa", "nivel", "fecha_corrida", "horizonte_meses", "mape_final", "wape_final", "productos_en_alerta")
    list_filter = ("nivel",)

from django.contrib import admin

from core.models import Actividad, Empresa, Pedido, PedidoMovimiento


@admin.register(Empresa)
class EmpresaAdmin(admin.ModelAdmin):
    list_display = ("id", "nombre_empresa", "fecha_creacion")
    search_fields = ("nombre_empresa",)


@admin.register(Actividad)
class ActividadAdmin(admin.ModelAdmin):
    list_display = ("fecha", "empresa", "username", "tipo", "descripcion")
    list_filter = ("tipo",)


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ("empresa", "producto_id", "proveedor", "cantidad", "costo", "usuario", "fecha_hora")


@admin.register(PedidoMovimiento)
class PedidoMovimientoAdmin(admin.ModelAdmin):
    list_display = ("fecha_hora", "empresa", "producto_id", "accion", "cantidad", "costo", "usuario")
    list_filter = ("accion",)

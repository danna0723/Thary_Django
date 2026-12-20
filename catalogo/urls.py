"""Rutas del catálogo de productos sanitarios (namespace "catalogo")."""

from django.urls import path

from catalogo import views as v

app_name = "catalogo"

urlpatterns = [
    path("modelos/", v.modelos_lista, name="modelos_lista"),
    path("modelos/nuevo/", v.modelo_crear, name="modelo_crear"),
    path("modelos/<int:pk>/editar/", v.modelo_editar, name="modelo_editar"),
    path("modelos/<int:pk>/toggle/", v.modelo_toggle, name="modelo_toggle"),
    path("modelos/<str:codigo>/detalle/", v.modelo_detalle, name="modelo_detalle"),
    path("modelos/<str:codigo>/hijos/nuevo/", v.modelo_agregar_hijo, name="modelo_agregar_hijo"),
    path("modelos/<str:codigo>/hijos/vincular/", v.modelo_vincular_hijos, name="modelo_vincular_hijos"),
    path("modelos/<str:codigo>/hijos/<int:pk>/quitar/", v.modelo_quitar_hijo, name="modelo_quitar_hijo"),
    path("productos/", v.productos_lista, name="productos_lista"),
    path("productos/nuevo/", v.producto_crear, name="producto_crear"),
    path("productos/<int:pk>/", v.producto_detalle, name="producto_detalle"),
    path("productos/<int:pk>/editar/", v.producto_editar, name="producto_editar"),
    path("productos/<int:pk>/toggle/", v.producto_toggle, name="producto_toggle"),
    path("recalcular/", v.recalcular, name="recalcular"),
]

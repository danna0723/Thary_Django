from django.urls import path

from predicciones import views

app_name = "predicciones"

urlpatterns = [
    path("", views.index, name="index"),
    path("procesar", views.procesar, name="procesar"),
    path("dominio", views.dominio, name="dominio"),
    path("desarrollo", views.desarrollo, name="desarrollo"),
    path("dashboard", views.dashboard, name="dashboard"),
    path("reporte-demanda", views.reporte_demanda, name="reporte_demanda"),
    path("presupuesto", views.presupuesto, name="presupuesto"),
    path("calendario", views.calendario, name="calendario"),
    path("inventario", views.inventario, name="inventario"),
    path("pedido", views.pedido, name="pedido"),
    path("pedido/confirmar", views.pedido_confirmar, name="pedido_confirmar"),
    path("pedido/deshacer/<str:producto_id>", views.pedido_deshacer, name="pedido_deshacer"),
    path("descargar/<str:nombre_archivo>", views.descargar, name="descargar"),
    path("imagenes/<str:nombre_archivo>", views.imagenes, name="imagenes"),
]

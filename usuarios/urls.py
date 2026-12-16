from django.urls import path

from usuarios import views

app_name = "usuarios"

urlpatterns = [
    path("login", views.login, name="login"),
    path("registro", views.registro, name="registro"),
    path("usuarios/nuevo", views.usuarios_nuevo, name="usuarios_nuevo"),
    path("logout", views.logout, name="logout"),
    path("perfil", views.perfil, name="perfil"),
    path("actividad", views.actividad_empresa, name="actividad_empresa"),
]

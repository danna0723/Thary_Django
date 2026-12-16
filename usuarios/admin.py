from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from usuarios.models import Usuario


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    list_display = ("username", "nombre", "email", "rol", "empresa", "is_staff")
    list_filter = ("rol", "is_staff", "is_superuser")
    fieldsets = UserAdmin.fieldsets + (("Sistema", {"fields": ("nombre", "rol", "empresa")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Sistema", {"fields": ("nombre", "email", "rol", "empresa")}),)

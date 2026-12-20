from django import forms
from django.contrib import admin

from catalogo.models import ModeloProducto, Producto


class ProductoInlineForm(forms.ModelForm):
    """El hijo hereda la empresa de su madre. Como "empresa" no está en el
    inline, la unicidad (empresa, codigo) se valida aquí a mano: Django
    omite las restricciones que tocan campos que no están en el form."""

    class Meta:
        model = Producto
        fields = ["codigo", "descripcion", "cum", "unidad_medida", "ium", "registro_sanitario", "habilitado"]

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip()
        madre = self.instance.modelo_producto
        empresa_id = getattr(madre, "empresa_id", None)
        if empresa_id is not None:
            repetidos = Producto.objects.filter(empresa_id=empresa_id, codigo=codigo)
            if self.instance.pk:
                repetidos = repetidos.exclude(pk=self.instance.pk)
            if repetidos.exists():
                raise forms.ValidationError("Ya existe un producto con ese código en esta empresa.")
        return codigo


class ProductoInline(admin.TabularInline):
    model = Producto
    form = ProductoInlineForm
    fk_name = "modelo_producto"
    extra = 1
    fields = ["codigo", "descripcion", "cum", "unidad_medida", "ium", "registro_sanitario", "habilitado"]
    ordering = ["codigo"]
    show_change_link = True


@admin.register(ModeloProducto)
class ModeloProductoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descripcion", "tipo", "umb", "habilitado", "empresa")
    list_filter = ("tipo", "habilitado")
    search_fields = ("codigo", "descripcion")
    inlines = [ProductoInline]

    def save_formset(self, request, form, formset, change):
        if formset.model is Producto:
            for hijo in formset.save(commit=False):
                hijo.empresa = form.instance.empresa
                hijo.save()
            for eliminado in formset.deleted_objects:
                eliminado.delete()
            formset.save_m2m()
        else:
            super().save_formset(request, form, formset, change)


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descripcion", "modelo_producto", "habilitado", "empresa")
    list_filter = ("habilitado",)
    search_fields = ("codigo", "descripcion", "cum")

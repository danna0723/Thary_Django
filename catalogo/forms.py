"""
Formularios del catálogo de productos sanitarios.

La empresa nunca viaja en el formulario: la vista la pasa desde
request.empresa (fijada desde la sesión). Por eso la unicidad de "codigo" por empresa se valida
aquí (validate_unique de Django no la vería al no estar "empresa" en el
form) y el selector de producto madre solo ofrece madres de la empresa.
"""

from django import forms
from django.core.validators import RegexValidator

from catalogo.models import ModeloProducto, Producto

# El código aparece en URLs (/catalogo/modelos/<codigo>/detalle/) y como
# producto_id del CSV: sin "/" ni espacios al inicio/fin.
validar_codigo = RegexValidator(
    r"^[^/\\?#%]+$", "El código no puede contener los caracteres / \\ ? # %.",
)


class _FormEmpresa(forms.ModelForm):
    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        self.fields["codigo"].validators.append(validar_codigo)
        for campo in self.fields.values():
            clase = "form-check-input" if isinstance(campo.widget, forms.CheckboxInput) else "form-control"
            campo.widget.attrs.setdefault("class", clase)

    def _codigo_libre(self, modelo, codigo, mensaje):
        repetidos = modelo.objects.de_empresa(self.empresa).filter(codigo=codigo)
        if modelo is self._meta.model and self.instance.pk:
            repetidos = repetidos.exclude(pk=self.instance.pk)
        if repetidos.exists():
            raise forms.ValidationError(mensaje)

    def save(self, commit=True):
        self.instance.empresa = self.empresa
        return super().save(commit=commit)


class ModeloProductoForm(_FormEmpresa):
    class Meta:
        model = ModeloProducto
        fields = ["codigo", "descripcion", "tipo", "umb", "habilitado"]

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip()
        self._codigo_libre(ModeloProducto, codigo, "Ya existe un producto madre con ese código.")
        # Un producto madre y uno hijo con el mismo código se confundirían en
        # el pronóstico consolidado (ver predicciones/services/flujo.consolidar_por_madre).
        self._codigo_libre(Producto, codigo, "Ya existe un producto (hijo) con ese código.")
        return codigo


class ProductoForm(_FormEmpresa):
    class Meta:
        model = Producto
        fields = [
            "codigo", "descripcion", "modelo_producto", "cum", "unidad_medida",
            "ium", "registro_sanitario", "habilitado",
        ]
        labels = {"modelo_producto": "Producto madre"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "modelo_producto" in self.fields:
            self.fields["modelo_producto"].queryset = ModeloProducto.objects.de_empresa(self.empresa)
            self.fields["modelo_producto"].empty_label = "— Sin producto madre —"

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip()
        self._codigo_libre(Producto, codigo, "Ya existe un producto con ese código.")
        self._codigo_libre(ModeloProducto, codigo, "Ya existe un producto madre con ese código.")
        return codigo


class ProductoHijoForm(ProductoForm):
    """Alta de un producto hijo desde el detalle de su madre: la madre no se
    elige en el formulario, la fija la vista a partir de la URL (ya
    validada dentro de la empresa)."""

    class Meta(ProductoForm.Meta):
        fields = [f for f in ProductoForm.Meta.fields if f != "modelo_producto"]

    def __init__(self, *args, madre, **kwargs):
        kwargs.setdefault("prefix", "nuevo")
        super().__init__(*args, empresa=madre.empresa, **kwargs)
        self.madre = madre

    def save(self, commit=True):
        self.instance.modelo_producto = self.madre
        return super().save(commit=commit)

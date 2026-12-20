"""
Catálogo de productos sanitarios (dominio salud): CRUD de productos madre
(ModeloProducto) e hijos (Producto), detalle del pronóstico de una madre y
recálculo de las corridas tras editar el catálogo.

Aislamiento: todo objeto se busca dentro de request.user.empresa
(get_object_or_404 sobre .de_empresa()), así un id o código de otra empresa
responde 404.

Dependencias: los modelos, formularios y reglas del catálogo son de esta
app; solo la pestaña "Pronóstico" y el recálculo leen o ejecutan corridas,
y para eso usan los servicios públicos de predicciones (persistencia, flujo).
"""

from functools import wraps
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from catalogo.forms import ModeloProductoForm, ProductoForm, ProductoHijoForm
from catalogo.models import ModeloProducto, Producto
from catalogo.presentacion import contexto_pronostico
from catalogo.services import hay_cambios_sin_recalcular
from core.services.actividad import registrar as registrar_actividad
from predicciones.services.almacenamiento import carpeta_uploads
from predicciones.services.flujo import ejecutar_flujo
from predicciones.services.persistencia import cargar_corrida, ultima_ejecucion
from usuarios.decorators import admin_required


# Ajuste mínimo hasta unificar el acceso por empresa en un módulo compartido:
# mismo comportamiento que los helpers de predicciones/views.py, sin importar
# funciones privadas de otra app.
def _empresa(request):
    """Empresa del usuario logueado. Una cuenta sin empresa (p. ej. un
    superusuario de /admin/) no tiene datos: 404."""
    empresa = request.user.empresa
    if empresa is None:
        raise Http404("Tu cuenta no pertenece a ninguna empresa.")
    return empresa


def _nombre_usuario(request):
    return request.user.nombre or request.user.username


def _solo_salud(vista):
    """El catálogo solo existe para empresas del dominio salud."""

    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not _empresa(request).es_salud:
            messages.info(request, "El catálogo de productos sanitarios está disponible para empresas del sector Salud.")
            return redirect("predicciones:index" if request.user.es_admin else "predicciones:dashboard")
        return vista(request, *args, **kwargs)

    return envoltura


def _siguiente(request):
    """URL de regreso ("next"; "siguiente" se acepta por compatibilidad) solo
    si es una ruta interna del sitio; si no, "". Así crear / editar /
    habilitar desde el detalle de una madre vuelve a ese mismo detalle."""
    siguiente = (
        request.POST.get("next") or request.GET.get("next")
        or request.POST.get("siguiente") or request.GET.get("siguiente") or ""
    )
    if siguiente and url_has_allowed_host_and_scheme(
        siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return siguiente
    return ""


def _volver(request, por_defecto):
    return redirect(_siguiente(request) or por_defecto)


def _contexto_comun(empresa):
    ultima = ultima_ejecucion(empresa)
    return {
        "hay_cambios_sin_recalcular": hay_cambios_sin_recalcular(
            empresa, ultima.fecha_corrida if ultima is not None else None,
        ),
        "tiene_corrida": ultima is not None,
        "n_sin_madre": Producto.objects.de_empresa(empresa).filter(modelo_producto__isnull=True).count(),
    }


# --- Productos madre --------------------------------------------------------

@admin_required
@_solo_salud
@require_GET
def modelos_lista(request):
    empresa = _empresa(request)
    modelos = ModeloProducto.objects.de_empresa(empresa).annotate(n_hijos=Count("productos"))
    q = request.GET.get("q", "").strip()
    if q:
        modelos = modelos.filter(Q(codigo__icontains=q) | Q(descripcion__icontains=q))
    estado = request.GET.get("estado", "")
    if estado == "habilitados":
        modelos = modelos.filter(habilitado=True)
    elif estado == "deshabilitados":
        modelos = modelos.filter(habilitado=False)
    return render(request, "catalogo/modelos_lista.html", {
        "modelos": modelos, "q": q, "estado": estado, **_contexto_comun(empresa),
    })


def _guardar_modelo(request, instancia=None):
    empresa = _empresa(request)
    detalle_anterior = reverse("catalogo:modelo_detalle", args=[instancia.codigo]) if instancia else None
    form = ModeloProductoForm(request.POST or None, instance=instancia, empresa=empresa)
    if request.method == "POST" and form.is_valid():
        modelo = form.save()
        messages.success(request, f"Producto madre {modelo.codigo} guardado.")
        # Si cambió el código, un "next" al detalle anterior daría 404.
        if detalle_anterior and _siguiente(request).startswith(detalle_anterior):
            return redirect("catalogo:modelo_detalle", codigo=modelo.codigo)
        return _volver(request, "catalogo:modelos_lista")
    return render(request, "catalogo/modelo_form.html", {
        "form": form, "objeto": instancia, "siguiente": _siguiente(request),
    })


@admin_required
@_solo_salud
def modelo_crear(request):
    return _guardar_modelo(request)


@admin_required
@_solo_salud
def modelo_editar(request, pk):
    modelo = get_object_or_404(ModeloProducto.objects.de_empresa(_empresa(request)), pk=pk)
    return _guardar_modelo(request, modelo)


@admin_required
@_solo_salud
@require_POST
def modelo_toggle(request, pk):
    modelo = get_object_or_404(ModeloProducto.objects.de_empresa(_empresa(request)), pk=pk)
    modelo.habilitado = not modelo.habilitado
    modelo.save(update_fields=["habilitado", "actualizado"])
    estado = "habilitado" if modelo.habilitado else "deshabilitado"
    messages.success(request, f"Producto madre {modelo.codigo} {estado}. Recalcula los pronósticos para reflejarlo.")
    return _volver(request, "catalogo:modelos_lista")


# --- Productos hijo ---------------------------------------------------------

@admin_required
@_solo_salud
@require_GET
def productos_lista(request):
    empresa = _empresa(request)
    productos = Producto.objects.de_empresa(empresa).select_related("modelo_producto")
    madres = ModeloProducto.objects.de_empresa(empresa)

    madre_sel = None
    madre_id = request.GET.get("madre", "")
    if madre_id.isdigit():
        madre_sel = madres.filter(pk=int(madre_id)).first()
        if madre_sel is not None:
            productos = productos.filter(modelo_producto=madre_sel)
    sin_madre = request.GET.get("sin_madre") == "1"
    if sin_madre:
        productos = productos.filter(modelo_producto__isnull=True)
    q = request.GET.get("q", "").strip()
    if q:
        productos = productos.filter(
            Q(codigo__icontains=q) | Q(descripcion__icontains=q) | Q(cum__icontains=q)
        )
    return render(request, "catalogo/productos_lista.html", {
        "productos": productos, "madres": madres, "madre_sel": madre_sel,
        "sin_madre": sin_madre, "q": q, **_contexto_comun(empresa),
    })


def _guardar_producto(request, instancia=None):
    empresa = _empresa(request)
    inicial = {}
    madre_id = request.GET.get("madre", "")
    if instancia is None and madre_id.isdigit():
        inicial["modelo_producto"] = ModeloProducto.objects.de_empresa(empresa).filter(pk=int(madre_id)).first()
    form = ProductoForm(request.POST or None, instance=instancia, initial=inicial, empresa=empresa)
    if request.method == "POST" and form.is_valid():
        producto = form.save()
        messages.success(request, f"Producto {producto.codigo} guardado.")
        return _volver(request, "catalogo:productos_lista")
    return render(request, "catalogo/producto_form.html", {
        "form": form, "objeto": instancia, "siguiente": _siguiente(request),
    })


@admin_required
@_solo_salud
def producto_crear(request):
    return _guardar_producto(request)


@admin_required
@_solo_salud
def producto_editar(request, pk):
    producto = get_object_or_404(Producto.objects.de_empresa(_empresa(request)), pk=pk)
    return _guardar_producto(request, producto)


@admin_required
@_solo_salud
@require_POST
def producto_toggle(request, pk):
    producto = get_object_or_404(Producto.objects.de_empresa(_empresa(request)), pk=pk)
    producto.habilitado = not producto.habilitado
    producto.save(update_fields=["habilitado", "actualizado"])
    estado = "habilitado" if producto.habilitado else "deshabilitado"
    messages.success(request, f"Producto {producto.codigo} {estado}. Recalcula los pronósticos para reflejarlo.")
    return _volver(request, "catalogo:productos_lista")


# --- Detalle del pronóstico de un producto madre ------------------------------

MAX_SIN_MADRE_VISIBLES = 200


def _madre_de(request, codigo):
    return get_object_or_404(ModeloProducto.objects.de_empresa(_empresa(request)), codigo=codigo)


def _render_detalle(request, madre, form_hijo=None, pestana="hijos", status=200):
    """Ventana maestro-detalle de un producto madre:
    - pestaña "hijos": sus productos hijos del catálogo, con acciones;
    - pestaña "agregar" (solo admin): alta de un hijo nuevo ya vinculado y
      vínculo en lote de productos sin madre;
    - pestaña "pronostico": consolidado de la madre + pronóstico por hijo."""
    empresa = madre.empresa
    contexto = {
        "madre": madre, "pestana": pestana,
        # Regreso tras editar / habilitar / quitar: siempre el detalle por GET
        # (no la URL de un POST que se esté re-renderizando con errores).
        "url_volver": _url_detalle(madre),
        **_contexto_pronostico(madre),
    }
    if request.user.es_admin:
        buscar = request.GET.get("buscar", "").strip()
        sin_madre = Producto.objects.de_empresa(empresa).filter(modelo_producto__isnull=True)
        if buscar:
            sin_madre = sin_madre.filter(
                Q(codigo__icontains=buscar) | Q(descripcion__icontains=buscar) | Q(cum__icontains=buscar)
            )
        total_sin_madre = sin_madre.count()
        contexto.update({
            "form_hijo": form_hijo or ProductoHijoForm(madre=madre),
            "sin_madre": sin_madre[:MAX_SIN_MADRE_VISIBLES],
            "total_sin_madre": total_sin_madre,
            "max_sin_madre": MAX_SIN_MADRE_VISIBLES,
            "buscar": buscar,
            **_contexto_comun(empresa),
        })
    return render(request, "catalogo/modelo_detalle.html", contexto, status=status)


@login_required
@_solo_salud
@require_GET
def modelo_detalle(request, codigo):
    madre = _madre_de(request, codigo)
    pestana = request.GET.get("pestana", "hijos")
    if pestana not in ("hijos", "agregar", "pronostico") or (pestana == "agregar" and not request.user.es_admin):
        pestana = "hijos"
    return _render_detalle(request, madre, pestana=pestana)


def _url_detalle(madre, pestana="hijos"):
    return f"{reverse('catalogo:modelo_detalle', args=[madre.codigo])}?pestana={pestana}"


@admin_required
@_solo_salud
@require_POST
def modelo_agregar_hijo(request, codigo):
    """Crea un producto hijo nuevo ya vinculado a la madre de la URL."""
    madre = _madre_de(request, codigo)
    form = ProductoHijoForm(request.POST, madre=madre)
    if not form.is_valid():
        return _render_detalle(request, madre, form_hijo=form, pestana="agregar", status=400)
    hijo = form.save()
    messages.success(request, f"Producto {hijo.codigo} creado dentro de {madre.codigo}.")
    return redirect(_url_detalle(madre))


@admin_required
@_solo_salud
@require_POST
def modelo_vincular_hijos(request, codigo):
    """Vincula a la madre los productos sin madre marcados. Solo acepta
    productos de la misma empresa que aún no tienen madre; cada uno se
    guarda con .save() para que "actualizado" marque el catálogo como
    cambiado (aviso de recálculo)."""
    madre = _madre_de(request, codigo)
    ids = [int(v) for v in request.POST.getlist("productos") if v.isdigit()]
    productos = Producto.objects.de_empresa(madre.empresa).filter(pk__in=ids, modelo_producto__isnull=True)
    vinculados = 0
    for producto in productos:
        producto.modelo_producto = madre
        producto.save()
        vinculados += 1
    if vinculados:
        messages.success(request, f"Se vincularon {vinculados} producto(s) a {madre.codigo}. Recalcula los pronósticos para reflejarlo.")
    else:
        messages.error(request, "No seleccionaste ningún producto sin madre para vincular.")
    return redirect(_url_detalle(madre, "hijos" if vinculados else "agregar"))


@admin_required
@_solo_salud
@require_POST
def modelo_quitar_hijo(request, codigo, pk):
    """Desvincula un hijo de la madre (queda sin madre; no se borra)."""
    madre = _madre_de(request, codigo)
    producto = get_object_or_404(Producto.objects.de_empresa(madre.empresa), pk=pk, modelo_producto=madre)
    producto.modelo_producto = None
    producto.save()
    messages.success(request, f"Producto {producto.codigo} quitado de {madre.codigo}. Recalcula los pronósticos para reflejarlo.")
    return redirect(_url_detalle(madre))


# --- Detalle de un producto hijo ------------------------------------------------

@login_required
@_solo_salud
@require_GET
def producto_detalle(request, pk):
    """Ficha completa de un producto hijo. Con ?parcial=1 devuelve solo la
    ficha, para mostrarla dentro de una ventana modal."""
    producto = get_object_or_404(
        Producto.objects.de_empresa(_empresa(request)).select_related("modelo_producto"), pk=pk,
    )
    plantilla = (
        "catalogo/_producto_ficha.html" if request.GET.get("parcial") == "1"
        else "catalogo/producto_detalle.html"
    )
    return render(request, plantilla, {"producto": producto, "siguiente": _siguiente(request)})


def _contexto_pronostico(madre):
    """Carga la última corrida consolidada de la empresa y su corrida de
    detalle enlazada, y arma con ellas la pestaña "Pronóstico"
    (ver catalogo/presentacion.py)."""
    ejecucion = ultima_ejecucion(madre.empresa)
    consolidado = cargar_corrida(ejecucion)
    detalle = cargar_corrida(ejecucion.ejecucion_detalle) if ejecucion is not None else None
    return contexto_pronostico(madre, consolidado, detalle)


# --- Recálculo ----------------------------------------------------------------

@admin_required
@_solo_salud
@require_POST
def recalcular(request):
    """Vuelve a correr el flujo de dos niveles con el último CSV subido y los
    mismos parámetros, para reflejar cambios del catálogo."""
    empresa = _empresa(request)
    ultima = ultima_ejecucion(empresa)
    ruta = Path(ultima.ruta_csv_origen) if ultima is not None and ultima.ruta_csv_origen else None

    # El CSV tiene que seguir existiendo y vivir en la carpeta de la empresa.
    if ruta is None or not ruta.is_file() or ruta.resolve().parent != carpeta_uploads(empresa).resolve():
        messages.error(request, "No se encontró el último archivo subido. Sube el CSV de nuevo para generar el pronóstico.")
        return redirect("predicciones:index")

    try:
        flujo = ejecutar_flujo(empresa, ruta, ultima.presupuesto_capital_trabajo, ultima.horizonte_meses)
    except ValueError as e:
        messages.error(request, str(e))
        return _volver(request, "catalogo:productos_lista")
    except Exception as e:
        messages.error(request, f"No se pudieron recalcular los pronósticos. Detalle técnico: {e}")
        return _volver(request, "catalogo:productos_lista")

    registrar_actividad(
        empresa, request.user.username, _nombre_usuario(request),
        "pronostico_recalculado", f"Recalculó los pronósticos con el archivo \"{ruta.name}\" tras editar el catálogo.",
    )
    if flujo.productos_creados:
        messages.info(request, f"Se agregaron {flujo.productos_creados} producto(s) nuevos al catálogo.")
    messages.success(request, "Pronósticos recalculados con el catálogo actual.")
    return _volver(request, reverse("predicciones:dashboard"))

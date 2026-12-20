"""
Pantallas del sistema de predicción (antes app/routes/main.py en Flask).

Toda vista toma la empresa de request.user.empresa, nunca de un parámetro
del cliente: ese es el aislamiento multiempresa.
"""

import csv
import io
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils._os import safe_join
from django.views.decorators.http import require_GET, require_POST

from catalogo.models import ModeloProducto, Producto
from catalogo.services import madres_por_codigo
from core.models import Empresa
from core.services.actividad import registrar as registrar_actividad
from core.services.empresa import cargar_nombre_empresa
from core.services.pedidos import cargar_movimientos, cargar_pedidos, quitar_pedido, registrar_pedido
from predicciones.services.almacenamiento import (
    carpeta_resultados,
    guardar_csv_subido,
    rutas_resultado,
)
from predicciones.presentacion import (
    contexto_calendario,
    contexto_dashboard,
    contexto_desarrollo,
    contexto_inventario,
    contexto_presupuesto,
)
from predicciones.services.flujo import ejecutar_flujo
from predicciones.services.persistencia import cargar_ultima_corrida
from predicciones.services.prediccion.combinacion import evaluar_combinacion
from usuarios.decorators import admin_required

EXTENSIONES_PERMITIDAS = {"csv"}


def extension_permitida(nombre_archivo):
    return "." in nombre_archivo and nombre_archivo.rsplit(".", 1)[1].lower() in EXTENSIONES_PERMITIDAS


def _empresa(request):
    """Empresa del usuario logueado. Una cuenta sin empresa (p. ej. un
    superusuario de /admin/) no tiene datos: 404."""
    empresa = request.user.empresa
    if empresa is None:
        raise Http404("Tu cuenta no pertenece a ninguna empresa.")
    return empresa


def _nombre_usuario(request):
    return request.user.nombre or request.user.username


def cargar_ultimo_resultado(empresa):
    """Última corrida de la empresa (o None) más "archivos": rutas a disco
    de las gráficas y CSV exportados, que no viven en la base de datos."""
    resultado = cargar_ultima_corrida(empresa)
    if resultado is None:
        return None
    resultado["archivos"] = {clave: str(ruta) for clave, ruta in rutas_resultado(empresa).items()}
    return resultado


def _contexto_madres(empresa):
    """En el dominio salud, {codigo: datos} de los productos madre, para que
    las tablas enlacen esas filas al detalle madre/hijos."""
    return {"madres": madres_por_codigo(empresa) if empresa.es_salud else {}}


def pantalla_sin_datos(request):
    """Qué mostrar si aún no hay CSV procesado. Al admin se le manda a
    subir uno; a un empleado se le muestra una pantalla de espera (mandarlo
    a "/" causaría un bucle de redirecciones, porque no es admin)."""
    if request.user.es_admin:
        messages.info(request, "Todavía no has subido ningún archivo. Sube un CSV primero.")
        return redirect("predicciones:index")
    return render(request, "predicciones/sin_datos.html")


@admin_required
@require_GET
def index(request):
    empresa = _empresa(request)
    contexto = {
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "empresa": empresa,
        "dominios": Empresa.DOMINIOS,
    }
    if empresa.es_salud:
        productos = Producto.objects.de_empresa(empresa)
        contexto.update({
            "n_madres": ModeloProducto.objects.de_empresa(empresa).count(),
            "n_productos": productos.count(),
            "n_sin_madre": productos.filter(modelo_producto__isnull=True).count(),
        })
    return render(request, "predicciones/index.html", contexto)


@admin_required
@require_POST
def dominio(request):
    """Guarda el sector de la empresa (salud / comercial / general)."""
    empresa = _empresa(request)
    valor = request.POST.get("dominio", "")
    if valor not in dict(Empresa.DOMINIOS):
        messages.error(request, "Selecciona un sector válido.")
        return redirect("predicciones:index")
    if valor != empresa.dominio:
        empresa.dominio = valor
        empresa.save(update_fields=["dominio"])
        registrar_actividad(
            empresa, request.user.username, _nombre_usuario(request),
            "dominio_cambiado", f"Cambió el sector de la empresa a \"{empresa.get_dominio_display()}\".",
        )
    messages.success(request, f"Sector de la empresa: {empresa.get_dominio_display()}.")
    return redirect("predicciones:index")


@admin_required
@require_POST
def procesar(request):
    empresa = _empresa(request)
    archivo = request.FILES.get("archivo")

    if archivo is None or not archivo.name:
        messages.error(request, "Debes seleccionar un archivo CSV antes de continuar.")
        return redirect("predicciones:index")

    if not extension_permitida(archivo.name):
        messages.error(request, "El archivo debe tener extensión .csv")
        return redirect("predicciones:index")

    if archivo.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        messages.error(
            request, f"El archivo supera el límite de {settings.MAX_UPLOAD_MB} MB. Sube un CSV más pequeño."
        )
        return redirect("predicciones:index")

    try:
        ruta_csv = guardar_csv_subido(empresa, archivo)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect("predicciones:index")

    # Presupuesto y horizonte son opcionales: vacío o inválido no bloquea la
    # subida, ejecutar_sistema cae a su valor por defecto.
    presupuesto = None
    presupuesto_texto = request.POST.get("presupuesto", "").strip()
    if presupuesto_texto:
        try:
            presupuesto = float(presupuesto_texto)
            if presupuesto <= 0:
                presupuesto = None
        except ValueError:
            presupuesto = None

    horizonte_meses = None
    horizonte_texto = request.POST.get("horizonte_meses", "").strip()
    if horizonte_texto:
        try:
            horizonte_meses = int(horizonte_texto)
        except ValueError:
            horizonte_meses = None

    try:
        # En el dominio salud corre el flujo de dos niveles (detalle por
        # presentación + consolidado por producto madre); en el resto, el
        # pipeline de siempre. Ver predicciones/services/flujo.py.
        flujo = ejecutar_flujo(empresa, ruta_csv, presupuesto, horizonte_meses)
    except ValueError as e:
        # Errores esperados, ya traducidos a un mensaje accionable.
        messages.error(request, str(e))
        return redirect("predicciones:index")
    except Exception as e:
        messages.error(
            request,
            "No se pudo procesar el archivo. Revisa que las columnas tengan el formato "
            f"esperado (ver la lista de columnas más abajo). Detalle técnico: {e}",
        )
        return redirect("predicciones:index")

    if flujo.productos_creados:
        messages.info(request, format_html(
            'Se agregaron {} producto(s) nuevos al catálogo. <a href="{}?sin_madre=1">Asígnales su producto madre</a> '
            'y luego recalcula los pronósticos.',
            flujo.productos_creados, reverse("catalogo:productos_lista"),
        ))

    registrar_actividad(
        empresa, request.user.username, _nombre_usuario(request),
        "archivo_subido", f"Subió el archivo \"{ruta_csv.name}\" y generó un nuevo pronóstico.",
    )
    return redirect("predicciones:dashboard")


@admin_required
@require_GET
def desarrollo(request):
    """Pantalla técnica: modelos, métricas, importancia, segmentación."""
    resultado = cargar_ultimo_resultado(_empresa(request))
    if resultado is None:
        messages.info(request, "Todavía no has subido ningún archivo. Sube un CSV primero.")
        return redirect("predicciones:index")

    filas_combinacion, detalle_combinacion = evaluar_combinacion(resultado["predicciones"])
    return render(
        request, "predicciones/desarrollo.html",
        contexto_desarrollo(resultado, filas_combinacion, detalle_combinacion),
    )


@login_required
@require_GET
def dashboard(request):
    """Demanda pronosticada por producto, sin tecnicismos."""
    resultado = cargar_ultimo_resultado(_empresa(request))
    if resultado is None:
        return pantalla_sin_datos(request)

    return render(request, "predicciones/dashboard.html", {
        **contexto_dashboard(resultado), **_contexto_madres(_empresa(request)),
    })


def _entero_o_none(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


@login_required
@require_GET
def reporte_demanda(request):
    """CSV con la tabla del dashboard; acepta ?desde=N&hasta=M (1-based,
    inclusive) sobre los meses pronosticados. Disponible para admin y
    empleado."""
    empresa = _empresa(request)
    resultado = cargar_ultimo_resultado(empresa)
    if resultado is None:
        return pantalla_sin_datos(request)

    meses_legibles = resultado["meses_pronosticados_legibles"]
    total_meses_disponibles = len(meses_legibles)

    desde = _entero_o_none(request.GET.get("desde")) or 1
    hasta = _entero_o_none(request.GET.get("hasta")) or total_meses_disponibles
    desde, hasta = sorted((desde, hasta))
    desde = max(1, min(desde, total_meses_disponibles))
    hasta = max(1, min(hasta, total_meses_disponibles))
    i_desde, i_hasta = desde - 1, hasta - 1

    meses_filtrados = meses_legibles[i_desde:i_hasta + 1]
    total_meses = len(meses_filtrados)

    buffer = io.StringIO()
    escritor = csv.writer(buffer)

    nombre_empresa = cargar_nombre_empresa(empresa)
    if nombre_empresa:
        escritor.writerow(["Empresa", nombre_empresa])
        escritor.writerow([])

    escritor.writerow(
        ["Producto", "Nombre", "Categoría", *meses_filtrados,
         f"Total {total_meses} mes(es)", "Total mínimo", "Total máximo"]
    )
    for fila in resultado["pronostico_pivot"]:
        valores_filtrados = fila["valores"][i_desde:i_hasta + 1]
        # "rangos" no existe en ejecuciones viejas: se usa el propio valor.
        rangos_filtrados = (fila.get("rangos") or [[v, v] for v in fila["valores"]])[i_desde:i_hasta + 1]
        escritor.writerow([
            fila["producto_id"],
            fila.get("nombre_producto") or "",
            fila.get("categoria") or "",
            *valores_filtrados,
            round(sum(valores_filtrados)),
            round(sum(r[0] for r in rangos_filtrados)),
            round(sum(r[1] for r in rangos_filtrados)),
        ])

    # "utf-8-sig" agrega el BOM que Excel necesita para acentos y "ñ".
    respuesta = HttpResponse(buffer.getvalue().encode("utf-8-sig"), content_type="text/csv")
    respuesta["Content-Disposition"] = "attachment; filename=reporte_demanda.csv"
    return respuesta


@login_required
@require_GET
def presupuesto(request):
    """Reposición, presupuesto y costos."""
    empresa = _empresa(request)
    resultado = cargar_ultimo_resultado(empresa)
    if resultado is None:
        return pantalla_sin_datos(request)
    return render(request, "predicciones/presupuesto.html", {
        **contexto_presupuesto(resultado, cargar_pedidos(empresa)), **_contexto_madres(empresa),
    })


@login_required
@require_GET
def calendario(request):
    """Fecha en que hay que pedir cada producto, limitada al horizonte
    configurado al subir el archivo (la fecha es una extrapolación lineal
    y más allá del horizonte no tiene respaldo del pronóstico)."""
    resultado = cargar_ultimo_resultado(_empresa(request))
    if resultado is None:
        return pantalla_sin_datos(request)

    return render(request, "predicciones/calendario.html", contexto_calendario(resultado))


@login_required
@require_GET
def inventario(request):
    """Estado actual del inventario por producto."""
    empresa = _empresa(request)
    resultado = cargar_ultimo_resultado(empresa)
    if resultado is None:
        return pantalla_sin_datos(request)
    return render(request, "predicciones/inventario.html", {
        **contexto_inventario(resultado), **_contexto_madres(empresa),
    })


@login_required
@require_GET
def pedido(request):
    """Productos en alerta: ya pedidos y pendientes de confirmar, más el
    historial de movimientos."""
    empresa = _empresa(request)
    resultado = cargar_ultimo_resultado(empresa)
    if resultado is None:
        return pantalla_sin_datos(request)

    pedidos = cargar_pedidos(empresa)
    alertas = [fila for fila in resultado["reorder"] if fila["ordenar"] == "SI"]

    pendientes = []
    confirmados = []
    for fila in alertas:
        pid = str(fila["producto_id"])
        if pid in pedidos:
            confirmados.append({**fila, **pedidos[pid]})
        else:
            pendientes.append(fila)

    pendientes.sort(key=lambda f: f.get("costo_estimado_pedido") or 0, reverse=True)
    confirmados.sort(key=lambda f: f.get("fecha_hora") or "", reverse=True)

    movimientos = list(reversed(cargar_movimientos(empresa)))
    return render(request, "predicciones/pedido.html", {
        "r": resultado, "pendientes": pendientes,
        "confirmados": confirmados, "movimientos": movimientos,
    })


@login_required
@require_POST
def pedido_confirmar(request):
    empresa = _empresa(request)
    resultado = cargar_ultimo_resultado(empresa)
    if resultado is None:
        return pantalla_sin_datos(request)

    productos_por_id = {str(fila["producto_id"]): fila for fila in resultado["reorder"]}
    seleccionados = request.POST.getlist("confirmar")

    if not seleccionados:
        messages.error(request, "No seleccionaste ningún producto para confirmar.")
        return redirect("predicciones:pedido")

    usuario = _nombre_usuario(request)
    confirmados_ahora = 0
    for producto_id in seleccionados:
        fila = productos_por_id.get(producto_id)
        if fila is None:
            continue
        # Cantidad y costo salen del análisis vigente, no del formulario:
        # el usuario elige el proveedor, no puede alterar cantidades ni costos.
        registrar_pedido(
            empresa=empresa,
            producto_id=producto_id,
            proveedor=request.POST.get(f"proveedor_{producto_id}") or "Sin especificar",
            cantidad=fila.get("cantidad_sugerida_pedido"),
            costo=fila.get("costo_estimado_pedido"),
            usuario=usuario,
        )
        confirmados_ahora += 1

    if confirmados_ahora:
        lista = ", ".join(seleccionados[:5]) + ("…" if len(seleccionados) > 5 else "")
        registrar_actividad(
            empresa, request.user.username, usuario,
            "pedido_confirmado", f"Confirmó {confirmados_ahora} pedido(s): {lista}",
        )

    messages.success(request, f"Se confirmaron {confirmados_ahora} pedido(s).")
    return redirect("predicciones:pedido")


@login_required
@require_POST
def pedido_deshacer(request, producto_id):
    empresa = _empresa(request)
    quitar_pedido(empresa, producto_id)
    registrar_actividad(
        empresa, request.user.username, _nombre_usuario(request),
        "pedido_deshecho", f"Deshizo la confirmación del pedido de {producto_id}.",
    )
    messages.success(request, "Se deshizo la confirmación del pedido.")
    return redirect("predicciones:pedido")


def _archivo_de_empresa(request, nombre_archivo):
    """Ruta de un archivo DENTRO de la carpeta de resultados de la empresa
    del usuario. safe_join rechaza "..", rutas absolutas y cualquier cosa
    que salga de esa carpeta (path traversal o carpeta de otra empresa);
    todo caso inválido es 404."""
    carpeta = carpeta_resultados(_empresa(request))
    try:
        ruta = safe_join(str(carpeta), nombre_archivo)
    except (SuspiciousFileOperation, ValueError):
        raise Http404("Archivo no encontrado.")
    ruta = Path(ruta)
    if not ruta.is_file():
        raise Http404("Archivo no encontrado.")
    return ruta


@admin_required
@require_GET
def descargar(request, nombre_archivo):
    ruta = _archivo_de_empresa(request, nombre_archivo)
    return FileResponse(open(ruta, "rb"), as_attachment=True, filename=ruta.name)


@admin_required
@require_GET
def imagenes(request, nombre_archivo):
    ruta = _archivo_de_empresa(request, nombre_archivo)
    return FileResponse(open(ruta, "rb"), as_attachment=False, filename=ruta.name)

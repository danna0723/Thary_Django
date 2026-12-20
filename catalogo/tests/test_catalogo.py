"""
Catálogo de productos sanitarios (dominio salud) y pronóstico en dos niveles.

- Modelos y aislamiento por empresa del catálogo.
- Dominio de la empresa y acceso al catálogo.
- CRUD de madres (ACETAMINOFEN) e hijos (ACETAMINOFEN DOLEX) antes y después
  de subir el CSV.
- Consolidación de ventas por producto madre (DataFrames pequeños, sin motor).
- Flujo real de dos niveles (subconjunto del CSV clínico) y recálculo.
- Enlaces madre -> detalle en dashboard / inventario / presupuesto.
"""

import pandas as pd
import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from catalogo.forms import ModeloProductoForm, ProductoForm
from catalogo.models import ModeloProducto, Producto
from catalogo.services import hay_cambios_sin_recalcular as _hay_cambios_desde
from catalogo.services import sincronizar_productos
from conftest import CSV_CLINICA, cliente_de
from core.models import Actividad, Empresa
from predicciones.models import Ejecucion
from predicciones.services.flujo import consolidar_por_madre, filtrar_habilitados
from predicciones.services.persistencia import (
    cargar_corrida,
    cargar_ultima_corrida,
    guardar_resultado,
    ultima_ejecucion,
)


def hay_cambios_sin_recalcular(empresa):
    """Lo mismo que muestra la barra del catálogo: cambios posteriores a la
    última corrida consolidada de la empresa."""
    ultima = ultima_ejecucion(empresa)
    return _hay_cambios_desde(empresa, ultima.fecha_corrida if ultima is not None else None)


def _salud(usuario):
    empresa = usuario.empresa
    empresa.dominio = Empresa.SALUD
    empresa.save()
    return empresa


@pytest.fixture
def salud_a(admin_a):
    return _salud(admin_a)


@pytest.fixture
def salud_b(admin_b):
    return _salud(admin_b)


def _madre(empresa, codigo="ACETAMINOFEN", **extra):
    return ModeloProducto.objects.create(
        empresa=empresa, codigo=codigo, descripcion=extra.pop("descripcion", codigo),
        tipo=ModeloProducto.MEDICAMENTO, umb="tableta", **extra,
    )


def _hijo(empresa, codigo, madre=None, **extra):
    return Producto.objects.create(
        empresa=empresa, codigo=codigo, descripcion=extra.pop("descripcion", codigo),
        modelo_producto=madre, **extra,
    )


# --- Modelos ----------------------------------------------------------------

class TestModelos:
    def test_codigo_unico_por_empresa(self, empresa_a, empresa_b):
        _madre(empresa_a)
        _madre(empresa_b)  # mismo código en otra empresa: permitido
        with pytest.raises(IntegrityError), transaction.atomic():
            _madre(empresa_a)

        _hijo(empresa_a, "DOLEX")
        _hijo(empresa_b, "DOLEX")
        with pytest.raises(IntegrityError), transaction.atomic():
            _hijo(empresa_a, "DOLEX")

    def test_vinculo_madre_hijo_y_set_null(self, empresa_a):
        madre = _madre(empresa_a)
        dolex = _hijo(empresa_a, "ACETAMINOFEN DOLEX", madre)
        assert list(madre.productos.all()) == [dolex]

        madre.delete()
        dolex.refresh_from_db()
        assert dolex.modelo_producto is None

    def test_dominio_por_defecto_general(self, empresa_a):
        assert empresa_a.dominio == Empresa.GENERAL
        assert not empresa_a.es_salud


# --- Formularios --------------------------------------------------------------

class TestFormularios:
    def test_form_solo_ofrece_madres_de_la_empresa(self, empresa_a, empresa_b):
        propia = _madre(empresa_a, "PROPIA")
        ajena = _madre(empresa_b, "AJENA")
        opciones = list(ProductoForm(empresa=empresa_a).fields["modelo_producto"].queryset)
        assert propia in opciones and ajena not in opciones

        form = ProductoForm({"codigo": "X1", "descripcion": "X", "modelo_producto": ajena.pk, "habilitado": "on"}, empresa=empresa_a)
        assert not form.is_valid()
        assert "modelo_producto" in form.errors

    def test_codigo_repetido_en_la_empresa(self, empresa_a, empresa_b):
        _hijo(empresa_a, "DOLEX")
        datos = {"codigo": "DOLEX", "descripcion": "otro", "habilitado": "on"}
        assert not ProductoForm(datos, empresa=empresa_a).is_valid()
        assert ProductoForm(datos, empresa=empresa_b).is_valid()

    def test_madre_e_hijo_no_comparten_codigo(self, empresa_a):
        _hijo(empresa_a, "ACETAMINOFEN")
        form = ModeloProductoForm(
            {"codigo": "ACETAMINOFEN", "descripcion": "A", "tipo": "medicamento", "umb": "tableta"},
            empresa=empresa_a,
        )
        assert not form.is_valid()

    def test_codigo_sin_barras(self, empresa_a):
        form = ProductoForm({"codigo": "A/B", "descripcion": "x"}, empresa=empresa_a)
        assert not form.is_valid()

    def test_editar_conserva_su_propio_codigo(self, empresa_a):
        dolex = _hijo(empresa_a, "DOLEX")
        form = ProductoForm({"codigo": "DOLEX", "descripcion": "nuevo"}, instance=dolex, empresa=empresa_a)
        assert form.is_valid(), form.errors


# --- Dominio ----------------------------------------------------------------

class TestDominio:
    def test_admin_guarda_dominio(self, admin_a):
        r = cliente_de(admin_a).post(reverse("predicciones:dominio"), {"dominio": "salud"})
        assert r.status_code == 302
        admin_a.empresa.refresh_from_db()
        assert admin_a.empresa.dominio == "salud"
        assert Actividad.objects.filter(empresa=admin_a.empresa, tipo="dominio_cambiado").exists()

    def test_dominio_invalido(self, admin_a):
        cliente_de(admin_a).post(reverse("predicciones:dominio"), {"dominio": "militar"})
        admin_a.empresa.refresh_from_db()
        assert admin_a.empresa.dominio == "general"

    def test_empleado_no_cambia_dominio(self, empleado_a):
        cliente_de(empleado_a).post(reverse("predicciones:dominio"), {"dominio": "salud"})
        empleado_a.empresa.refresh_from_db()
        assert empleado_a.empresa.dominio == "general"

    def test_index_muestra_acceso_solo_en_salud(self, admin_a):
        c = cliente_de(admin_a)
        html = c.get(reverse("predicciones:index")).content.decode()
        assert 'id="form-dominio"' in html
        assert 'id="acceso-catalogo"' not in html

        _salud(admin_a)
        html = c.get(reverse("predicciones:index")).content.decode()
        assert 'id="acceso-catalogo"' in html
        assert reverse("catalogo:productos_lista") in html

    def test_catalogo_cerrado_fuera_de_salud(self, admin_a):
        r = cliente_de(admin_a).get(reverse("catalogo:modelos_lista"))
        assert r.status_code == 302
        assert r.url == reverse("predicciones:index")


# --- CRUD por vistas ---------------------------------------------------------

class TestCrud:
    def test_crear_editar_deshabilitar_antes_del_csv(self, admin_a, salud_a):
        c = cliente_de(admin_a)
        r = c.post(reverse("catalogo:modelo_crear"), {
            "codigo": "ACETAMINOFEN", "descripcion": "Acetaminofén", "tipo": "medicamento",
            "umb": "tableta", "habilitado": "on",
        })
        assert r.status_code == 302, r.content.decode()
        madre = ModeloProducto.objects.get(empresa=salud_a, codigo="ACETAMINOFEN")

        r = c.post(reverse("catalogo:producto_crear"), {
            "codigo": "ACETAMINOFEN DOLEX", "descripcion": "Acetaminofén Dolex 500 mg",
            "modelo_producto": madre.pk, "cum": "19912345-1", "habilitado": "on",
        })
        assert r.status_code == 302
        dolex = Producto.objects.get(empresa=salud_a, codigo="ACETAMINOFEN DOLEX")
        assert dolex.modelo_producto == madre

        r = c.post(reverse("catalogo:producto_editar", args=[dolex.pk]), {
            "codigo": "ACETAMINOFEN DOLEX", "descripcion": "Dolex forte", "modelo_producto": madre.pk,
            "registro_sanitario": "INVIMA 2020M-1", "habilitado": "on",
        })
        assert r.status_code == 302
        dolex.refresh_from_db()
        assert dolex.descripcion == "Dolex forte" and dolex.registro_sanitario == "INVIMA 2020M-1"

        c.post(reverse("catalogo:producto_toggle", args=[dolex.pk]))
        dolex.refresh_from_db()
        assert dolex.habilitado is False
        c.post(reverse("catalogo:modelo_toggle", args=[madre.pk]))
        madre.refresh_from_db()
        assert madre.habilitado is False

    def test_formularios_renderizan(self, admin_a, salud_a):
        madre = _madre(salud_a)
        dolex = _hijo(salud_a, "DOLEX", madre)
        c = cliente_de(admin_a)
        for url in [
            reverse("catalogo:modelo_crear"), reverse("catalogo:modelo_editar", args=[madre.pk]),
            reverse("catalogo:producto_crear") + f"?madre={madre.pk}",
            reverse("catalogo:producto_editar", args=[dolex.pk]),
        ]:
            r = c.get(url)
            assert r.status_code == 200, url
            assert "csrfmiddlewaretoken" in r.content.decode()
        r = c.get(reverse("catalogo:producto_crear") + f"?madre={madre.pk}")
        assert r.context["form"].initial["modelo_producto"] == madre

    def test_listas_y_filtros(self, admin_a, salud_a):
        madre = _madre(salud_a)
        _hijo(salud_a, "DOLEX", madre, descripcion="ACETAMINOFEN DOLEX")
        _hijo(salud_a, "HUERFANO", descripcion="SIN MADRE")
        c = cliente_de(admin_a)

        html = c.get(reverse("catalogo:modelos_lista")).content.decode()
        assert "ACETAMINOFEN" in html

        html = c.get(reverse("catalogo:productos_lista"), {"madre": madre.pk}).content.decode()
        assert "ACETAMINOFEN DOLEX" in html and "SIN MADRE" not in html

        html = c.get(reverse("catalogo:productos_lista"), {"sin_madre": "1"}).content.decode()
        assert "SIN MADRE" in html and "ACETAMINOFEN DOLEX" not in html
        assert "csrfmiddlewaretoken" in html

    def test_siguiente_externo_se_ignora(self, admin_a, salud_a):
        dolex = _hijo(salud_a, "DOLEX")
        r = cliente_de(admin_a).post(
            reverse("catalogo:producto_toggle", args=[dolex.pk]), {"siguiente": "https://malo.example/"},
        )
        assert r.url == reverse("catalogo:productos_lista")

    def test_empleado_no_entra_al_crud(self, empleado_a, salud_a):
        r = cliente_de(empleado_a).get(reverse("catalogo:productos_lista"))
        assert r.status_code == 302
        assert r.url == reverse("predicciones:dashboard")


# --- Aislamiento ---------------------------------------------------------------

class TestAislamiento:
    def test_b_no_ve_ni_modifica_el_catalogo_de_a(self, admin_a, admin_b, salud_a, salud_b):
        madre = _madre(salud_a, "MADRE_SOLO_A_991")
        hijo = _hijo(salud_a, "HIJO_SOLO_A_991", madre)
        c = cliente_de(admin_b)

        for url in [reverse("catalogo:modelos_lista"), reverse("catalogo:productos_lista")]:
            html = c.get(url).content.decode()
            assert "MADRE_SOLO_A_991" not in html and "HIJO_SOLO_A_991" not in html

        assert c.get(reverse("catalogo:modelo_editar", args=[madre.pk])).status_code == 404
        assert c.get(reverse("catalogo:producto_editar", args=[hijo.pk])).status_code == 404
        assert c.post(reverse("catalogo:modelo_toggle", args=[madre.pk])).status_code == 404
        assert c.post(reverse("catalogo:producto_toggle", args=[hijo.pk])).status_code == 404
        assert c.get(reverse("catalogo:modelo_detalle", args=[madre.codigo])).status_code == 404
        r = c.post(reverse("catalogo:producto_editar", args=[hijo.pk]), {"codigo": "X", "descripcion": "X"})
        assert r.status_code == 404

        madre.refresh_from_db()
        hijo.refresh_from_db()
        assert madre.habilitado and hijo.habilitado and hijo.codigo == "HIJO_SOLO_A_991"

    def test_sincronizar_no_cruza_empresas(self, empresa_a, empresa_b):
        _hijo(empresa_b, "2101", descripcion="De B")
        df = pd.DataFrame({"producto_id": [2101, 2101], "nombre_producto": ["OMEPRAZOL", "OMEPRAZOL"]})
        assert sincronizar_productos(empresa_a, df) == 1
        assert Producto.objects.get(empresa=empresa_a, codigo="2101").descripcion == "OMEPRAZOL"
        assert Producto.objects.get(empresa=empresa_b, codigo="2101").descripcion == "De B"


# --- Consolidación (sin motor) -----------------------------------------------

def _ventas():
    """Dos hijos de ACETAMINOFEN (DOLEX y GENFAR) y un hijo sin madre, dos meses."""
    filas = []
    for fecha in ["2022-01-31", "2022-02-28"]:
        filas += [
            {"fecha": fecha, "producto_id": "DOLEX", "nombre_producto": "ACETAMINOFEN DOLEX", "demanda": 10,
             "inventario": 5.0, "costo_unitario": 100.0, "lead_time_semanas": 1.0},
            {"fecha": fecha, "producto_id": "GENFAR", "nombre_producto": "ACETAMINOFEN GENFAR", "demanda": 30,
             "inventario": 15.0, "costo_unitario": 200.0, "lead_time_semanas": 3.0},
            {"fecha": fecha, "producto_id": "SUERO", "nombre_producto": "SUERO", "demanda": 7,
             "inventario": 2.0, "costo_unitario": 50.0, "lead_time_semanas": 2.0},
        ]
    df = pd.DataFrame(filas)
    df["fecha"] = pd.to_datetime(df["fecha"])
    return df


class TestConsolidacion:
    def test_suma_ventas_y_stock_promedia_costos(self, empresa_a):
        madre = _madre(empresa_a, descripcion="ACETAMINOFEN")
        _hijo(empresa_a, "DOLEX", madre)
        _hijo(empresa_a, "GENFAR", madre)
        _hijo(empresa_a, "SUERO")

        out = consolidar_por_madre(empresa_a, _ventas())
        acet = out[out["producto_id"] == "ACETAMINOFEN"]
        assert len(acet) == 2
        assert list(acet["demanda"]) == [40, 40]
        assert list(acet["inventario"]) == [20.0, 20.0]
        assert list(acet["costo_unitario"]) == [150.0, 150.0]
        assert list(acet["lead_time_semanas"]) == [3.0, 3.0]
        assert set(acet["nombre_producto"]) == {"ACETAMINOFEN"}
        # Fechadas a fin de mes: el motor no las toma por mes incompleto.
        assert [d.strftime("%Y-%m-%d") for d in acet["fecha"]] == ["2022-01-31", "2022-02-28"]

        suero = out[out["producto_id"] == "SUERO"]
        assert list(suero["demanda"]) == [7, 7] and list(suero["inventario"]) == [2.0, 2.0]
        assert set(out["producto_id"]) == {"ACETAMINOFEN", "SUERO"}

    def test_filtrar_habilitados(self, empresa_a):
        madre = _madre(empresa_a)
        _hijo(empresa_a, "DOLEX", madre)
        _hijo(empresa_a, "GENFAR", madre)
        _hijo(empresa_a, "SUERO", habilitado=False)
        assert set(filtrar_habilitados(empresa_a, _ventas())["producto_id"]) == {"DOLEX", "GENFAR"}

        madre.habilitado = False
        madre.save()
        assert filtrar_habilitados(empresa_a, _ventas()).empty

    def test_choque_de_codigos(self, empresa_a, empresa_b):
        madre = _madre(empresa_a, "SUERO")
        _hijo(empresa_a, "DOLEX", madre)
        with pytest.raises(ValueError, match="SUERO"):
            consolidar_por_madre(empresa_a, _ventas())


# --- Sincronización con el CSV -------------------------------------------------

class TestSincronizacion:
    def test_crea_sin_madre_no_duplica_ni_pisa(self, empresa_a):
        df = _ventas()
        assert sincronizar_productos(empresa_a, df) == 3
        assert set(Producto.objects.de_empresa(empresa_a).values_list("codigo", flat=True)) == {"DOLEX", "GENFAR", "SUERO"}
        assert not Producto.objects.de_empresa(empresa_a).filter(modelo_producto__isnull=False).exists()

        dolex = Producto.objects.get(empresa=empresa_a, codigo="DOLEX")
        assert dolex.descripcion == "ACETAMINOFEN DOLEX"
        dolex.descripcion = "Editada por el usuario"
        dolex.save()

        assert sincronizar_productos(empresa_a, df) == 0
        dolex.refresh_from_db()
        assert dolex.descripcion == "Editada por el usuario"

    def test_codigo_existente_antes_del_csv_se_respeta(self, empresa_a):
        madre = _madre(empresa_a)
        _hijo(empresa_a, "DOLEX", madre, descripcion="Creado antes")
        sincronizar_productos(empresa_a, _ventas())
        dolex = Producto.objects.get(empresa=empresa_a, codigo="DOLEX")
        assert dolex.modelo_producto == madre and dolex.descripcion == "Creado antes"


# --- Pantallas con corridas sintéticas -----------------------------------------

def _corrida(empresa, codigos, nivel=Ejecucion.CONSOLIDADO, detalle=None):
    """Guarda una corrida mínima con un mes pronosticado por código."""
    pronostico, reorden = [], []
    for i, codigo in enumerate(codigos, start=1):
        pronostico.append({
            "producto_id": codigo, "nombre_producto": f"Nombre {codigo}", "categoria": "MED",
            "mes_pronosticado": "2026-07", "horizonte": 1, "prediccion_final": 10.0 * i,
            "prediccion_min": 8.0 * i, "prediccion_max": 12.0 * i, "estado_error": "medido",
            "metodo_usado": "Media móvil",
        })
        reorden.append({
            "producto_id": codigo, "nombre_producto": f"Nombre {codigo}", "categoria": "MED",
            "inventario_actual": 3.0 * i, "punto_reorden": 5.0, "ordenar": "SI",
            "cantidad_sugerida_pedido": 4.0, "costo_unitario": 10.0, "costo_estimado_pedido": 40.0,
            "valor_inventario_actual": 30.0, "categoria_abc": "A",
        })
    return guardar_resultado(
        {"horizonte_meses": 1, "pronostico_futuro": pronostico, "reorder": reorden,
         "productos_en_alerta": len(codigos), "productos_sin_dato_inventario": 0},
        empresa, nivel=nivel, ejecucion_detalle=detalle,
    )


@pytest.fixture
def catalogo_con_corridas(salud_a, media_tmp):
    madre = _madre(salud_a, descripcion="ACETAMINOFEN")
    _hijo(salud_a, "DOLEX", madre, descripcion="ACETAMINOFEN DOLEX")
    _hijo(salud_a, "GENFAR", madre, descripcion="ACETAMINOFEN GENFAR")
    detalle = _corrida(salud_a, ["DOLEX", "GENFAR", "SUERO"], nivel=Ejecucion.DETALLE)
    _corrida(salud_a, ["ACETAMINOFEN", "SUERO"], detalle=detalle)
    return madre


class TestPantallas:
    def test_pantallas_cargan_la_corrida_consolidada(self, catalogo_con_corridas, salud_a):
        resultado = cargar_ultima_corrida(salud_a)
        assert {p["producto_id"] for p in resultado["pronostico_pivot"]} == {"ACETAMINOFEN", "SUERO"}

    @pytest.mark.parametrize("ruta", ["predicciones:dashboard", "predicciones:inventario", "predicciones:presupuesto"])
    def test_fila_madre_enlaza_al_detalle(self, admin_a, catalogo_con_corridas, ruta):
        html = cliente_de(admin_a).get(reverse(ruta)).content.decode()
        assert reverse("catalogo:modelo_detalle", args=["ACETAMINOFEN"]) in html
        assert "Producto madre · 2 presentaciones" in html
        # SUERO no es madre: sin enlace.
        assert reverse("catalogo:modelo_detalle", args=["SUERO"]) not in html

    def test_sin_dominio_salud_no_hay_enlaces(self, admin_a, catalogo_con_corridas, salud_a):
        salud_a.dominio = Empresa.GENERAL
        salud_a.save()
        html = cliente_de(admin_a).get(reverse("predicciones:dashboard")).content.decode()
        assert "/catalogo/" not in html

    def test_detalle_muestra_madre_e_hijos(self, empleado_a, catalogo_con_corridas):
        r = cliente_de(empleado_a).get(reverse("catalogo:modelo_detalle", args=["ACETAMINOFEN"]))
        assert r.status_code == 200
        html = r.content.decode()
        assert "Pronóstico consolidado" in html
        assert "ACETAMINOFEN DOLEX" in html and "ACETAMINOFEN GENFAR" in html
        assert r.context["fila_madre"]["valores"] == [10]
        hijos = {f["producto"].codigo: f["pronostico"]["valores"] for f in r.context["filas_hijos"]}
        assert hijos == {"DOLEX": [10], "GENFAR": [20]}
        assert {s["clave"] for s in r.context["series"]} == {"DOLEX", "GENFAR"}

    def test_detalle_sin_corrida_de_detalle(self, admin_a, salud_a, media_tmp):
        _madre(salud_a)
        _corrida(salud_a, ["ACETAMINOFEN"])
        html = cliente_de(admin_a).get(reverse("catalogo:modelo_detalle", args=["ACETAMINOFEN"])).content.decode()
        assert "no tiene detalle por presentación" in html

    def test_aviso_cambios_sin_recalcular(self, admin_a, catalogo_con_corridas, salud_a):
        assert not hay_cambios_sin_recalcular(salud_a)
        dolex = Producto.objects.get(empresa=salud_a, codigo="DOLEX")
        dolex.habilitado = False
        dolex.save()
        assert hay_cambios_sin_recalcular(salud_a)
        html = cliente_de(admin_a).get(reverse("catalogo:productos_lista")).content.decode()
        assert "Recalcular pronósticos" in html and "El catálogo cambió" in html


# --- Flujo real de dos niveles (motor completo, subconjunto del CSV) -------------

N_PRODUCTOS_FLUJO = 12


@pytest.fixture
def csv_pequeno(tmp_path):
    df = pd.read_csv(CSV_CLINICA, dtype={"producto_id": str})
    codigos = df["producto_id"].drop_duplicates().head(N_PRODUCTOS_FLUJO)
    ruta = tmp_path / "ventas_salud.csv"
    df[df["producto_id"].isin(codigos)].to_csv(ruta, index=False)
    return ruta


def _subir(cliente, ruta):
    with open(ruta, "rb") as f:
        return cliente.post(reverse("predicciones:procesar"), {"archivo": f, "horizonte_meses": "2"})


@pytest.mark.django_db
def test_flujo_dos_niveles_y_recalculo(admin_a, salud_a, media_tmp, csv_pequeno, empleado_a):
    c = cliente_de(admin_a)

    # Antes del CSV: ACETAMINOFEN con una presentación que coincide con un código del archivo.
    madre = _madre(salud_a, descripcion="ACETAMINOFEN")
    _hijo(salud_a, "2101", madre, descripcion="ACETAMINOFEN DOLEX")

    r = _subir(c, csv_pequeno)
    assert r.status_code == 302 and r.url == reverse("predicciones:dashboard")

    # Los códigos nuevos del CSV quedan en el catálogo sin madre.
    productos = Producto.objects.de_empresa(salud_a)
    assert productos.count() == N_PRODUCTOS_FLUJO
    assert productos.filter(modelo_producto__isnull=True).count() == N_PRODUCTOS_FLUJO - 1
    assert productos.get(codigo="2101").descripcion == "ACETAMINOFEN DOLEX"

    consolidada = Ejecucion.objects.get(empresa=salud_a, nivel=Ejecucion.CONSOLIDADO)
    detalle = consolidada.ejecucion_detalle
    assert detalle is not None and detalle.nivel == Ejecucion.DETALLE
    assert consolidada.ruta_csv_origen.endswith("ventas_salud.csv")

    pivot_c = {p["producto_id"] for p in cargar_corrida(consolidada)["pronostico_pivot"]}
    pivot_d = {p["producto_id"] for p in cargar_corrida(detalle)["pronostico_pivot"]}
    assert "ACETAMINOFEN" in pivot_c and "2101" not in pivot_c
    assert "2101" in pivot_d and "ACETAMINOFEN" not in pivot_d
    assert len(pivot_d) == N_PRODUCTOS_FLUJO

    # Después del CSV: se asigna un segundo hijo (traído por el CSV) a la madre
    # y se deshabilita otro producto; el recálculo lo refleja.
    otro, deshabilitado = productos.filter(modelo_producto__isnull=True).order_by("codigo")[:2]
    r = c.post(reverse("catalogo:producto_editar", args=[otro.pk]), {
        "codigo": otro.codigo, "descripcion": "ACETAMINOFEN GENFAR", "modelo_producto": madre.pk, "habilitado": "on",
    })
    assert r.status_code == 302
    c.post(reverse("catalogo:producto_toggle", args=[deshabilitado.pk]))
    assert hay_cambios_sin_recalcular(salud_a)

    # La demanda histórica de la madre en el CSV consolidado = suma de sus hijos.
    from predicciones.services.almacenamiento import carpeta_uploads
    from predicciones.services.flujo import leer_ventas

    assert cliente_de(empleado_a).post(reverse("catalogo:recalcular")).status_code == 302
    assert Ejecucion.objects.filter(empresa=salud_a).count() == 2  # el empleado no recalcula

    r = c.post(reverse("catalogo:recalcular"))
    assert r.status_code == 302
    assert Ejecucion.objects.filter(empresa=salud_a).count() == 4
    assert not hay_cambios_sin_recalcular(salud_a)
    assert Actividad.objects.filter(empresa=salud_a, tipo="pronostico_recalculado").exists()

    original = leer_ventas(csv_pequeno)
    original["producto_id"] = original["producto_id"].astype(str)
    consolidado_csv = pd.read_csv(carpeta_uploads(salud_a) / "consolidado_ventas_salud.csv", dtype={"producto_id": str})
    esperado = original[original["producto_id"].isin(["2101", otro.codigo])]["demanda"].sum()
    assert consolidado_csv[consolidado_csv["producto_id"] == "ACETAMINOFEN"]["demanda"].sum() == esperado
    assert deshabilitado.codigo not in set(consolidado_csv["producto_id"])

    ultima = cargar_ultima_corrida(salud_a)
    nueva_detalle = Ejecucion.objects.filter(empresa=salud_a, nivel=Ejecucion.DETALLE).order_by("-id").first()
    pivot_d = {p["producto_id"] for p in cargar_corrida(nueva_detalle)["pronostico_pivot"]}
    assert deshabilitado.codigo not in pivot_d and otro.codigo in pivot_d
    assert otro.codigo not in {p["producto_id"] for p in ultima["pronostico_pivot"]}

    # Detalle de la madre: consolidado arriba, sus dos presentaciones abajo.
    r = c.get(reverse("catalogo:modelo_detalle", args=["ACETAMINOFEN"]))
    assert r.status_code == 200
    assert r.context["fila_madre"] is not None
    assert {f["producto"].codigo for f in r.context["filas_hijos"] if f["pronostico"]} == {"2101", otro.codigo}


@pytest.mark.django_db
def test_empresa_general_sigue_con_una_sola_corrida(admin_a, media_tmp, csv_pequeno):
    r = _subir(cliente_de(admin_a), csv_pequeno)
    assert r.status_code == 302 and r.url == reverse("predicciones:dashboard")
    ejecuciones = Ejecucion.objects.filter(empresa=admin_a.empresa)
    assert ejecuciones.count() == 1
    unica = ejecuciones.get()
    assert unica.nivel == Ejecucion.CONSOLIDADO and unica.ejecucion_detalle is None
    assert not Producto.objects.de_empresa(admin_a.empresa).exists()
    assert len(cargar_ultima_corrida(admin_a.empresa)["pronostico_pivot"]) == N_PRODUCTOS_FLUJO


# --- Ventana maestro-detalle del producto madre -----------------------------------

@pytest.fixture
def madre_con_hijos(salud_a):
    madre = _madre(salud_a, descripcion="ACETAMINOFEN")
    _hijo(salud_a, "DOLEX", madre, descripcion="ACETAMINOFEN DOLEX", cum="19912345-1")
    return madre


def _url(nombre, *args):
    return reverse(f"catalogo:{nombre}", args=args)


class TestMaestroDetalle:
    def test_lista_de_madres_enlaza_al_detalle(self, admin_a, madre_con_hijos):
        r = cliente_de(admin_a).get(_url("modelos_lista"))
        html = r.content.decode()
        detalle = _url("modelo_detalle", "ACETAMINOFEN")
        # "Detalle" es la única entrada a los hijos de la madre.
        assert f'href="{detalle}" class="cat-btn cat-btn--sm cat-btn--tonal btn-detalle-madre"' in html
        assert "Presentaciones" not in html
        assert "?pestana=agregar" not in html
        assert f"?madre={madre_con_hijos.pk}" not in html  # el contador de hijos es solo texto
        assert '<span class="cat-contador" title="Productos hijos vinculados">1</span>' in html
        # Se conservan Editar y Habilitar/Deshabilitar en la fila.
        assert _url("modelo_editar", madre_con_hijos.pk) in html
        assert _url("modelo_toggle", madre_con_hijos.pk) in html and "Deshabilitar" in html

    def test_botones_del_catalogo_usan_el_sistema_de_temas(self, admin_a, madre_con_hijos):
        c = cliente_de(admin_a)
        dolex = madre_con_hijos.productos.get()
        for url in [
            _url("modelos_lista"), _url("productos_lista"), _url("modelo_detalle", "ACETAMINOFEN"),
            _url("modelo_crear"), _url("producto_editar", dolex.pk), _url("producto_detalle", dolex.pk),
        ]:
            html = c.get(url).content.decode()
            contenido = html.split('<article class="content">', 1)[1]
            assert "cat-btn" in contenido, url
            assert 'class="btn ' not in contenido, url
            assert 'style="' not in contenido, url

    def test_detalle_muestra_hijos_y_formularios_al_admin(self, admin_a, madre_con_hijos, salud_a):
        _hijo(salud_a, "HUERFANO_1", descripcion="SIN MADRE 1")
        r = cliente_de(admin_a).get(_url("modelo_detalle", "ACETAMINOFEN"))
        html = r.content.decode()
        assert r.status_code == 200
        assert 'id="tabla-hijos-catalogo"' in html and "ACETAMINOFEN DOLEX" in html and "19912345-1" in html
        assert _url("producto_detalle", madre_con_hijos.productos.get().pk) in html
        assert _url("modelo_agregar_hijo", "ACETAMINOFEN") in html
        assert _url("modelo_vincular_hijos", "ACETAMINOFEN") in html
        assert "SIN MADRE 1" in html
        assert "Quitar de esta madre" in html
        assert html.count("csrfmiddlewaretoken") >= 4

    def test_empleado_solo_lee(self, empleado_a, madre_con_hijos):
        r = cliente_de(empleado_a).get(_url("modelo_detalle", "ACETAMINOFEN") + "?pestana=agregar")
        html = r.content.decode()
        assert r.status_code == 200 and "ACETAMINOFEN DOLEX" in html
        assert r.context["pestana"] == "hijos"
        for prohibido in [
            _url("modelo_agregar_hijo", "ACETAMINOFEN"), _url("modelo_vincular_hijos", "ACETAMINOFEN"),
            "Quitar de esta madre", "Editar producto madre", "panel-agregar",
        ]:
            assert prohibido not in html

    def test_crear_hijo_desde_la_madre(self, admin_a, madre_con_hijos, salud_a):
        r = cliente_de(admin_a).post(_url("modelo_agregar_hijo", "ACETAMINOFEN"), {
            "nuevo-codigo": "ACETAMINOFEN GENFAR", "nuevo-descripcion": "Acetaminofén Genfar 500 mg",
            "nuevo-cum": "2002-1", "nuevo-habilitado": "on",
            "nuevo-modelo_producto": "999",  # se ignora: la madre sale de la URL
        })
        assert r.status_code == 302
        assert r.url == _url("modelo_detalle", "ACETAMINOFEN") + "?pestana=hijos"
        genfar = Producto.objects.get(empresa=salud_a, codigo="ACETAMINOFEN GENFAR")
        assert genfar.modelo_producto == madre_con_hijos and genfar.cum == "2002-1"
        assert madre_con_hijos.productos.count() == 2

    def test_crear_hijo_con_codigo_repetido_muestra_errores(self, admin_a, madre_con_hijos):
        r = cliente_de(admin_a).post(_url("modelo_agregar_hijo", "ACETAMINOFEN"), {
            "nuevo-codigo": "DOLEX", "nuevo-descripcion": "otro",
        })
        assert r.status_code == 400
        assert r.context["pestana"] == "agregar"
        assert "Ya existe un producto con ese código." in r.content.decode()
        assert madre_con_hijos.productos.count() == 1

    def test_vincular_en_lote_y_quitar(self, admin_a, madre_con_hijos, salud_a, empresa_b):
        h1 = _hijo(salud_a, "CSV_1")
        h2 = _hijo(salud_a, "CSV_2")
        otra = _madre(salud_a, "IBUPROFENO")
        ya_con_madre = _hijo(salud_a, "IBU_400", otra)
        ajeno = _hijo(empresa_b, "AJENO")
        antes = {p.pk: p.actualizado for p in (h1, h2)}
        c = cliente_de(admin_a)

        r = c.post(_url("modelo_vincular_hijos", "ACETAMINOFEN"), {
            "productos": [h1.pk, h2.pk, ya_con_madre.pk, ajeno.pk, "x"],
        })
        assert r.status_code == 302
        for p in (h1, h2, ya_con_madre, ajeno):
            p.refresh_from_db()
        assert h1.modelo_producto == madre_con_hijos and h2.modelo_producto == madre_con_hijos
        assert h1.actualizado > antes[h1.pk] and h2.actualizado > antes[h2.pk]
        # No roba hijos de otra madre ni toca productos de otra empresa.
        assert ya_con_madre.modelo_producto == otra
        assert ajeno.modelo_producto is None and ajeno.empresa == empresa_b
        assert not hay_cambios_sin_recalcular(salud_a)  # aún no hay corrida

        marca = h1.actualizado
        r = c.post(_url("modelo_quitar_hijo", "ACETAMINOFEN", h1.pk))
        assert r.status_code == 302
        h1.refresh_from_db()
        assert h1.modelo_producto is None and h1.actualizado > marca
        assert Producto.objects.filter(pk=h1.pk).exists()  # no se borra

        # Quitar un producto que no es hijo de esa madre: 404.
        assert c.post(_url("modelo_quitar_hijo", "ACETAMINOFEN", ya_con_madre.pk)).status_code == 404

    def test_quitar_marca_cambios_sin_recalcular(self, admin_a, catalogo_con_corridas, salud_a):
        assert not hay_cambios_sin_recalcular(salud_a)
        dolex = Producto.objects.get(empresa=salud_a, codigo="DOLEX")
        cliente_de(admin_a).post(_url("modelo_quitar_hijo", "ACETAMINOFEN", dolex.pk))
        assert hay_cambios_sin_recalcular(salud_a)

    def test_vincular_sin_seleccion(self, admin_a, madre_con_hijos):
        r = cliente_de(admin_a).post(_url("modelo_vincular_hijos", "ACETAMINOFEN"), {})
        assert r.url.endswith("?pestana=agregar")

    def test_editar_y_toggle_vuelven_al_detalle(self, admin_a, madre_con_hijos):
        dolex = madre_con_hijos.productos.get()
        volver = _url("modelo_detalle", "ACETAMINOFEN") + "?pestana=hijos"
        c = cliente_de(admin_a)

        r = c.post(_url("producto_toggle", dolex.pk), {"next": volver})
        assert r.url == volver
        r = c.post(_url("producto_editar", dolex.pk), {
            "codigo": "DOLEX", "descripcion": "Dolex", "modelo_producto": madre_con_hijos.pk,
            "habilitado": "on", "next": volver,
        })
        assert r.url == volver
        r = c.post(_url("producto_toggle", dolex.pk), {"next": "//malo.example/x"})
        assert r.url == _url("productos_lista")

    def test_editar_codigo_de_madre_vuelve_al_detalle_nuevo(self, admin_a, madre_con_hijos):
        r = cliente_de(admin_a).post(_url("modelo_editar", madre_con_hijos.pk), {
            "codigo": "PARACETAMOL", "descripcion": "x", "tipo": "medicamento", "umb": "tableta",
            "habilitado": "on", "next": _url("modelo_detalle", "ACETAMINOFEN") + "?pestana=hijos",
        })
        assert r.url == _url("modelo_detalle", "PARACETAMOL")


class TestDetalleProducto:
    def test_pagina_y_parcial(self, empleado_a, admin_a, madre_con_hijos):
        dolex = madre_con_hijos.productos.get()
        r = cliente_de(empleado_a).get(_url("producto_detalle", dolex.pk))
        html = r.content.decode()
        assert r.status_code == 200
        assert "19912345-1" in html and "ACETAMINOFEN DOLEX" in html
        assert _url("modelo_detalle", "ACETAMINOFEN") in html
        assert _url("producto_editar", dolex.pk) not in html  # el empleado no ve acciones

        r = cliente_de(admin_a).get(_url("producto_detalle", dolex.pk), {"parcial": "1", "next": "/catalogo/productos/"})
        html = r.content.decode()
        assert "<html" not in html and 'class="ficha-producto"' in html
        assert _url("producto_editar", dolex.pk) in html and "csrfmiddlewaretoken" in html

    def test_sin_madre(self, admin_a, salud_a):
        p = _hijo(salud_a, "SUELTO")
        html = cliente_de(admin_a).get(_url("producto_detalle", p.pk)).content.decode()
        assert "Sin producto madre" in html

    def test_lista_de_productos_abre_el_detalle(self, admin_a, madre_con_hijos):
        html = cliente_de(admin_a).get(_url("productos_lista")).content.decode()
        assert "btn-detalle-producto" in html and 'id="modal-producto"' in html
        assert _url("producto_detalle", madre_con_hijos.productos.get().pk) in html


class TestAislamientoMaestroDetalle:
    def test_admin_b_recibe_404(self, admin_b, salud_b, madre_con_hijos, salud_a):
        dolex = madre_con_hijos.productos.get()
        huerfano = _hijo(salud_a, "HUERFANO_A")
        c = cliente_de(admin_b)

        assert c.post(_url("modelo_agregar_hijo", "ACETAMINOFEN"), {"nuevo-codigo": "X", "nuevo-descripcion": "X"}).status_code == 404
        assert c.post(_url("modelo_vincular_hijos", "ACETAMINOFEN"), {"productos": [huerfano.pk]}).status_code == 404
        assert c.post(_url("modelo_quitar_hijo", "ACETAMINOFEN", dolex.pk)).status_code == 404
        assert c.get(_url("producto_detalle", dolex.pk)).status_code == 404
        assert c.get(_url("producto_detalle", dolex.pk), {"parcial": "1"}).status_code == 404

        # Con una madre propia de mismo código, tampoco alcanza productos de A.
        propia = _madre(salud_b, "ACETAMINOFEN")
        c.post(_url("modelo_vincular_hijos", "ACETAMINOFEN"), {"productos": [huerfano.pk]})
        assert c.post(_url("modelo_quitar_hijo", "ACETAMINOFEN", dolex.pk)).status_code == 404
        huerfano.refresh_from_db()
        dolex.refresh_from_db()
        assert huerfano.modelo_producto is None and dolex.modelo_producto == madre_con_hijos
        assert not propia.productos.exists()
        assert not Producto.objects.filter(codigo="X").exists()

    def test_empleado_no_modifica(self, empleado_a, madre_con_hijos, salud_a):
        dolex = madre_con_hijos.productos.get()
        huerfano = _hijo(salud_a, "HUERFANO_A")
        c = cliente_de(empleado_a)
        for url, datos in [
            (_url("modelo_agregar_hijo", "ACETAMINOFEN"), {"nuevo-codigo": "X", "nuevo-descripcion": "X"}),
            (_url("modelo_vincular_hijos", "ACETAMINOFEN"), {"productos": [huerfano.pk]}),
            (_url("modelo_quitar_hijo", "ACETAMINOFEN", dolex.pk), {}),
            (_url("producto_toggle", dolex.pk), {}),
            (_url("producto_editar", dolex.pk), {"codigo": "Y", "descripcion": "Y"}),
        ]:
            r = c.post(url, datos)
            assert r.status_code == 302 and r.url == reverse("predicciones:dashboard"), url
        dolex.refresh_from_db()
        huerfano.refresh_from_db()
        assert dolex.modelo_producto == madre_con_hijos and dolex.habilitado and dolex.codigo == "DOLEX"
        assert huerfano.modelo_producto is None
        assert not Producto.objects.filter(codigo="X").exists()

    def test_escrituras_solo_por_post(self, admin_a, madre_con_hijos):
        dolex = madre_con_hijos.productos.get()
        c = cliente_de(admin_a)
        for url in [
            _url("modelo_agregar_hijo", "ACETAMINOFEN"), _url("modelo_vincular_hijos", "ACETAMINOFEN"),
            _url("modelo_quitar_hijo", "ACETAMINOFEN", dolex.pk),
        ]:
            assert c.get(url).status_code == 405, url


# --- Django Admin -----------------------------------------------------------------

class TestAdminInline:
    def test_inline_lista_y_crea_hijos_con_la_empresa_de_la_madre(self, madre_con_hijos, salud_a, django_user_model):
        from django.test import Client

        su = django_user_model.objects.create_superuser("root", "root@x.co", "secreto1")
        c = Client()
        c.force_login(su)
        url = reverse("admin:catalogo_modeloproducto_change", args=[madre_con_hijos.pk])
        html = c.get(url).content.decode()
        assert "ACETAMINOFEN DOLEX" in html and 'name="productos-0-codigo"' in html

        dolex = madre_con_hijos.productos.get()
        datos = {
            "empresa": salud_a.pk, "codigo": "ACETAMINOFEN", "descripcion": "ACETAMINOFEN",
            "tipo": "medicamento", "umb": "tableta", "habilitado": "on",
            "productos-TOTAL_FORMS": "2", "productos-INITIAL_FORMS": "1",
            "productos-MIN_NUM_FORMS": "0", "productos-MAX_NUM_FORMS": "1000",
            "productos-0-id": dolex.pk, "productos-0-modelo_producto": madre_con_hijos.pk,
            "productos-0-codigo": "DOLEX", "productos-0-descripcion": "Dolex editado", "productos-0-habilitado": "on",
            "productos-1-modelo_producto": madre_con_hijos.pk,
            "productos-1-codigo": "GENFAR", "productos-1-descripcion": "Genfar", "productos-1-habilitado": "on",
        }
        r = c.post(url, datos)
        assert r.status_code == 302, r.content.decode()[:2000]
        genfar = Producto.objects.get(codigo="GENFAR")
        assert genfar.empresa == salud_a and genfar.modelo_producto == madre_con_hijos
        dolex.refresh_from_db()
        assert dolex.descripcion == "Dolex editado"

        # Código repetido dentro de la empresa: error de formulario, no IntegrityError.
        datos.update({"productos-TOTAL_FORMS": "3", "productos-INITIAL_FORMS": "2",
                      "productos-1-id": genfar.pk,
                      "productos-2-modelo_producto": madre_con_hijos.pk,
                      "productos-2-codigo": "DOLEX", "productos-2-descripcion": "dup", "productos-2-habilitado": "on"})
        r = c.post(url, datos)
        assert r.status_code == 200
        assert "Ya existe un producto con ese código" in r.content.decode()

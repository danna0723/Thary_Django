"""
Prueba de aislamiento entre empresas (corrección E de la revisión).

Dos empresas distintas en la misma base. La empresa A tiene una corrida, un
pedido confirmado y un archivo de resultados. Con una sesión de la empresa B
no se debe poder leer, modificar ni descargar nada de A: las consultas
filtran por la empresa del usuario autenticado y los archivos viven en la
carpeta del UUID de cada empresa.

Portado de tests/test_aislamiento_empresas.py de Flask (que necesitaba MySQL
y armaba la sesión a mano); aquí cada cuenta inicia sesión con force_login.
"""

import pytest

from conftest import cliente_de
from core.services.pedidos import cargar_pedidos, registrar_pedido
from predicciones.services.almacenamiento import carpeta_resultados
from predicciones.services.persistencia import cargar_ultima_corrida, guardar_resultado

PRODUCTO_A = "PRODUCTO_SOLO_DE_A_7731"
ARCHIVO_A = "secreto_empresa_a_7731.txt"


@pytest.fixture
def entorno(admin_a, admin_b, media_tmp):
    empresa_a = admin_a.empresa
    fila = {
        "producto_id": PRODUCTO_A, "nombre_producto": "Producto de A", "categoria": "T",
        "mes_pronosticado": "2026-07", "horizonte": 1, "prediccion_xgboost": 10.0,
        "prediccion_regresion_lineal": 10.0, "prediccion_baseline": 10.0, "prediccion_final": 10.0,
        "prediccion_min": 8.0, "prediccion_max": 12.0, "estado_error": "medido", "metodo_usado": "Media móvil",
    }
    guardar_resultado({"horizonte_meses": 1, "pronostico_futuro": [fila]}, empresa_a)
    registrar_pedido(empresa_a, PRODUCTO_A, "Proveedor A", 5, 100.0, "ana")
    (carpeta_resultados(empresa_a) / ARCHIVO_A).write_text("datos de A", encoding="utf-8")
    return {"empresa_a": empresa_a, "empresa_b": admin_b.empresa, "admin_a": admin_a, "admin_b": admin_b}


class TestServiciosFiltranPorEmpresa:
    def test_b_no_ve_la_corrida_de_a(self, entorno):
        assert cargar_ultima_corrida(entorno["empresa_b"]) is None
        assert cargar_ultima_corrida(entorno["empresa_a"]) is not None

    def test_b_no_ve_los_pedidos_de_a(self, entorno):
        assert PRODUCTO_A not in cargar_pedidos(entorno["empresa_b"])
        assert PRODUCTO_A in cargar_pedidos(entorno["empresa_a"])


class TestRutasNoExponenDatosDeOtraEmpresa:
    @pytest.mark.parametrize(
        "ruta", ["/inicio", "/dashboard", "/reporte-demanda", "/pedido", "/presupuesto",
                 "/inventario", "/calendario"],
    )
    def test_b_no_recibe_datos_de_a(self, entorno, ruta):
        respuesta = cliente_de(entorno["admin_b"]).get(ruta)
        assert respuesta.status_code in (200, 302)
        assert PRODUCTO_A not in respuesta.content.decode()

    def test_a_si_ve_sus_propios_datos(self, entorno):
        """Control: si A tampoco viera su producto, la prueba de arriba no
        demostraría nada."""
        html = cliente_de(entorno["admin_a"]).get("/dashboard").content.decode()
        assert PRODUCTO_A in html

    def test_a_si_puede_descargar_su_archivo(self, entorno):
        respuesta = cliente_de(entorno["admin_a"]).get(f"/descargar/{ARCHIVO_A}")
        assert respuesta.status_code == 200
        assert b"".join(respuesta.streaming_content) == b"datos de A"

    def test_b_no_puede_descargar_el_archivo_de_a(self, entorno):
        cliente = cliente_de(entorno["admin_b"])
        respuesta = cliente.get(f"/descargar/{ARCHIVO_A}")
        assert respuesta.status_code == 404
        assert b"datos de A" not in respuesta.content

        # Tampoco saliendo de su carpeta hacia la del UUID de A.
        ajena = f"..%2F{entorno['empresa_a'].id.hex}%2F{ARCHIVO_A}"
        for prefijo in ("/descargar/", "/imagenes/"):
            respuesta = cliente.get(prefijo + ajena)
            assert respuesta.status_code == 404, prefijo
            assert b"datos de A" not in respuesta.content

    def test_b_no_puede_deshacer_el_pedido_de_a(self, entorno):
        cliente_de(entorno["admin_b"]).post(f"/pedido/deshacer/{PRODUCTO_A}")
        # El pedido de A tiene que seguir existiendo.
        assert PRODUCTO_A in cargar_pedidos(entorno["empresa_a"])

    def test_b_no_puede_confirmar_pedidos_en_nombre_de_a(self, entorno):
        cliente_de(entorno["admin_b"]).post("/pedido/confirmar", {"confirmar": PRODUCTO_A})
        assert cargar_pedidos(entorno["empresa_b"]) == {}

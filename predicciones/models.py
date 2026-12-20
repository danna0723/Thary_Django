"""
Resultado persistido de cada ejecución del pipeline de predicción.

Equivale a la tabla "ejecuciones" y sus siete tablas hijas que Flask creaba
en app/services/db.py (DDL + las columnas agregadas después en
COLUMNAS_NUEVAS). Los nombres de columna son los mismos que las claves de
los DataFrames del motor (predicciones/services/prediccion/), porque la
persistencia (predicciones/services/persistencia.py) los guarda tal cual.

Aislamiento: Ejecucion pertenece a una empresa (EmpresaScopedModel); las
tablas hijas cuelgan de una ejecución y se filtran por
ejecucion__empresa.
"""

from django.db import models

from core.models import EmpresaScopedModel


def _num():
    return models.FloatField(null=True, blank=True)


def _texto(largo):
    return models.CharField(max_length=largo, null=True, blank=True)


class Ejecucion(EmpresaScopedModel):
    """Una corrida del pipeline (un CSV subido y procesado).

    En empresas del dominio salud cada subida genera dos corridas: una de
    "detalle" (un pronóstico por presentación/SKU) y una "consolidado"
    (ventas sumadas por producto madre), enlazadas por ejecucion_detalle.
    En el resto de dominios hay una sola corrida, de nivel "consolidado".
    Las pantallas leen siempre la última corrida consolidada."""

    CONSOLIDADO = "consolidado"
    DETALLE = "detalle"
    NIVELES = [(CONSOLIDADO, "Consolidado"), (DETALLE, "Detalle")]

    nivel = models.CharField(max_length=12, choices=NIVELES, default=CONSOLIDADO)
    ejecucion_detalle = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="ejecucion_consolidada",
    )
    # CSV tal como lo subió el usuario; permite recalcular tras editar el catálogo.
    ruta_csv_origen = models.CharField(max_length=500, blank=True, default="")
    fecha_corrida = models.DateTimeField(auto_now_add=True)
    horizonte_meses = models.IntegerField(null=True, blank=True)
    presupuesto_capital_trabajo = _num()
    presupuesto_por_producto = _num()
    mape_final = _num()
    wape_final = _num()
    costo_total_pedidos_urgentes = _num()
    valor_total_inventario = _num()
    productos_sin_dato_inventario = models.IntegerField(null=True, blank=True)
    productos_en_alerta = models.IntegerField(null=True, blank=True)
    # Lista de features separadas por coma, como en Flask.
    features_regresion_lineal = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "ejecuciones"
        ordering = ["-fecha_corrida", "-id"]
        verbose_name = "ejecución"
        verbose_name_plural = "ejecuciones"

    def __str__(self):
        return f"Ejecución {self.pk} ({self.empresa_id})"


class ResultadoEjecucion(models.Model):
    """Base abstracta de las tablas hijas de una ejecución."""

    ejecucion = models.ForeignKey(Ejecucion, on_delete=models.CASCADE, related_name="+")

    class Meta:
        abstract = True
        ordering = ["id"]


class Segmentacion(ResultadoEjecucion):
    producto_id = _texto(64)
    nombre_producto = _texto(200)
    categoria = _texto(120)
    demanda_total = _num()
    media = _num()
    desviacion = _num()
    cv = _num()
    variabilidad = _texto(20)
    demanda_acumulada_pct = _num()
    categoria_abc = _texto(5)
    metodo_campeon = _texto(40)
    mae_media_movil = _num()
    mae_regresion_lineal = _num()
    mae_xgboost = _num()
    proveedor_principal = _texto(160)
    proveedor_alterno = _texto(160)

    class Meta(ResultadoEjecucion.Meta):
        db_table = "segmentacion"


class MetricaModelo(ResultadoEjecucion):
    modelo = _texto(60)
    mae = _num()
    rmse = _num()
    r2 = _num()
    mediana_error = _num()
    mape = _num()
    wape = _num()

    class Meta(ResultadoEjecucion.Meta):
        db_table = "metricas_modelos"


class PrediccionBacktest(ResultadoEjecucion):
    fecha = _texto(10)
    producto_id = _texto(64)
    demanda = _num()
    categoria_abc = _texto(5)
    variabilidad = _texto(20)
    prediccion_media_movil = _num()
    prediccion_regresion_lineal = _num()
    prediccion_xgboost = _num()
    prediccion_final = _num()
    error_final = _num()
    metodo_usado = _texto(40)

    class Meta(ResultadoEjecucion.Meta):
        db_table = "predicciones_backtest"


class PronosticoFuturo(ResultadoEjecucion):
    producto_id = _texto(64)
    nombre_producto = _texto(200)
    categoria = _texto(120)
    mes_pronosticado = _texto(7)
    horizonte = models.IntegerField(null=True, blank=True)
    prediccion_xgboost = _num()
    prediccion_regresion_lineal = _num()
    prediccion_baseline = _num()
    prediccion_final = _num()
    prediccion_min = _num()
    prediccion_max = _num()
    metodo_usado = _texto(40)
    estado_error = _texto(30)

    class Meta(ResultadoEjecucion.Meta):
        db_table = "pronostico_futuro"


class Reorden(ResultadoEjecucion):
    producto_id = _texto(64)
    nombre_producto = _texto(200)
    categoria = _texto(120)
    proveedor_principal = _texto(160)
    proveedor_alterno = _texto(160)
    categoria_abc = _texto(5)
    variabilidad = _texto(20)
    metodo_pronostico = _texto(40)
    demanda_promedio_mensual_pronosticada = _num()
    lead_time_semanas = _num()
    lead_time_meses = _num()
    stock_seguridad = _num()
    punto_reorden = _num()
    inventario_actual = _num()
    eoq = _num()
    limite_presupuesto_unidades = _num()
    cantidad_sugerida_pedido = _num()
    costo_unitario = _num()
    costo_estimado_pedido = _num()
    valor_inventario_actual = _num()
    fecha_estimada_pedido = _texto(10)
    dias_para_pedido = models.IntegerField(null=True, blank=True)
    ordenar = _texto(5)
    # Columnas agregadas después en Flask (COLUMNAS_NUEVAS).
    margen_unitario = _num()
    costo_ruptura_estimado = _num()
    stock_seguridad_lognormal = _num()
    punto_reorden_lognormal = _num()
    fuente_sigma = _texto(60)
    cantidad_ideal_pedido = _num()
    regla_cantidad = _texto(120)
    cantidad_sin_cubrir = _num()
    estado_presupuesto = _texto(30)
    stock_al_llegar_pedido = _num()
    riesgo_ruptura_durante_entrega = _texto(5)
    cobertura_despues_entrega_meses = _num()
    estado_error_historico = _texto(30)

    class Meta(ResultadoEjecucion.Meta):
        db_table = "reorder"
        verbose_name = "reorden"
        verbose_name_plural = "reorden"


class ValidacionFold(ResultadoEjecucion):
    fold = models.IntegerField(null=True, blank=True)
    meses_entrenamiento = models.IntegerField(null=True, blank=True)
    periodo_test = _texto(30)
    modelo = _texto(40)
    mae = _num()
    rmse = _num()
    mape = _num()
    wape = _num()

    class Meta(ResultadoEjecucion.Meta):
        db_table = "validacion_cruzada_folds"


class ValidacionResumen(ResultadoEjecucion):
    modelo = _texto(40)
    metrica = _texto(20)
    promedio = _num()
    desvio = _num()
    folds = models.IntegerField(null=True, blank=True)

    class Meta(ResultadoEjecucion.Meta):
        db_table = "validacion_cruzada_resumen"

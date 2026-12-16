"""Corre el pipeline ORIGINAL de Flask sin modificar su carpeta.

Se ejecuta como subproceso (con PYTHONDONTWRITEBYTECODE=1) para no importar
nada de Flask en el proceso de Django. No se importa app/__init__.py (que
necesita el paquete flask y SECRET_KEY): se registra un paquete "app" falso
cuyo __path__ apunta a la carpeta real, de modo que solo se ejecuta
app/services/prediccion/ y app/services/sistema_prediccion.py, con las
mismas librerías (pandas, xgboost...) que usa Django.

Uso: python flask_runner.py <raiz_flask> <csv> <carpeta_salida> <pickle_salida>
"""
import os
import pickle
import sys
import types

raiz, csv, carpeta, salida = sys.argv[1:5]

for nombre, ruta in (("app", "app"), ("app.services", os.path.join("app", "services"))):
    modulo = types.ModuleType(nombre)
    modulo.__path__ = [os.path.join(raiz, ruta)]
    sys.modules[nombre] = modulo

from app.services.sistema_prediccion import ejecutar_sistema  # noqa: E402

resultado = ejecutar_sistema(csv, carpeta)
with open(salida, "wb") as f:
    pickle.dump(resultado, f)

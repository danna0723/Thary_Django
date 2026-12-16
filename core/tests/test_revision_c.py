"""
Pruebas de la corrección C de la revisión (contradicciones entre requisitos,
escenarios y comportamiento).

- C2: login y registro aceptan 10 intentos por minuto y por IP. En Flask se
  comprobaba leyendo el Procfile, el README y los decoradores de
  flask-limiter; aquí se prueba el comportamiento real de django-ratelimit:
  la 11.ª petición recibe 429.
- C3: la cantidad sugerida muestra la regla usada y el texto de ayuda no
  presenta EOQ como salida general.
- C4: la política "un admin puede crear otros admins en su empresa" queda
  escrita en la pantalla de usuarios, y la cuenta creada siempre queda en
  la empresa del admin que la crea.
"""

from pathlib import Path

import pytest
from django.test import Client

from conftest import cliente_de
from usuarios.models import Usuario

RAIZ = Path(__file__).resolve().parents[2]


def _leer(ruta):
    return (RAIZ / ruta).read_text(encoding="utf-8")


class TestLimiteDeIntentosC2:
    DATOS = {
        "/login": {"identificador": "nadie", "password": "mal"},
        # Sin nombre de empresa: el registro falla validando, sin crear nada.
        "/registro": {"nombre": "X", "username": "x", "email": "x@x.co", "password": "secreto1"},
    }

    @pytest.mark.django_db
    @pytest.mark.parametrize("ruta", ["/login", "/registro"])
    def test_la_peticion_11_en_un_minuto_devuelve_429(self, ruta):
        cliente = Client()
        codigos = [cliente.post(ruta, self.DATOS[ruta]).status_code for _ in range(11)]
        assert codigos[:10] == [302] * 10
        assert codigos[10] == 429

    @pytest.mark.django_db
    @pytest.mark.parametrize("ruta", ["/login", "/registro"])
    def test_el_429_avisa_cuando_reintentar(self, ruta):
        cliente = Client()
        for _ in range(10):
            cliente.post(ruta, self.DATOS[ruta])
        respuesta = cliente.post(ruta, self.DATOS[ruta])
        assert respuesta.status_code == 429
        assert respuesta["Retry-After"] == "60"

    @pytest.mark.django_db
    def test_las_visitas_get_tambien_cuentan(self):
        """method=ALL: recargar la pantalla de login también consume cupo,
        igual que con flask-limiter."""
        cliente = Client()
        codigos = [cliente.get("/login").status_code for _ in range(11)]
        assert codigos[:10] == [200] * 10
        assert codigos[10] == 429

    @pytest.mark.django_db
    def test_el_limite_es_por_ip(self):
        bloqueada = Client(REMOTE_ADDR="10.0.0.1")
        for _ in range(11):
            bloqueada.post("/login", self.DATOS["/login"])
        assert bloqueada.post("/login", self.DATOS["/login"]).status_code == 429
        otra_ip = Client(REMOTE_ADDR="10.0.0.2")
        assert otra_ip.post("/login", self.DATOS["/login"]).status_code == 302

    @pytest.mark.django_db
    def test_login_y_registro_comparten_ip_pero_no_cupo(self):
        """Cada vista tiene su propio contador: agotar /login no bloquea
        /registro."""
        cliente = Client()
        for _ in range(11):
            cliente.post("/login", self.DATOS["/login"])
        assert cliente.post("/registro", self.DATOS["/registro"]).status_code == 302

    def test_login_y_registro_tienen_el_limite(self):
        codigo = _leer("usuarios/views.py")
        assert codigo.count('@ratelimit(key="ip", rate="10/m", method=ALL, block=True)') == 2


class TestCantidadSugeridaC3:
    def test_tabla_de_presupuesto_muestra_la_regla_por_producto(self):
        plantilla = _leer("templates/predicciones/presupuesto.html")
        assert "fila.regla_cantidad" in plantilla

    def test_ayuda_no_presenta_eoq_como_salida_general(self):
        plantilla = _leer("templates/predicciones/presupuesto.html")
        assert "depende de la regla indicada debajo" in plantilla
        assert "solo si hay costo de pedido y de mantenimiento" in plantilla

    def test_reglas_posibles_son_las_que_calcula_reposicion(self):
        reposicion = _leer("predicciones/services/prediccion/reposicion.py")
        for regla in ('regla_cantidad = "EOQ"',
                      'regla_cantidad = "punto de reorden - inventario"',
                      'regla_cantidad = "un mes de demanda',
                      'regla_cantidad = "sin necesidad de pedido"'):
            assert regla in reposicion

    def test_la_regla_se_ve_en_la_pantalla_renderizada(self, admin_a, resultado_guardado):
        html = cliente_de(admin_a).get("/presupuesto").content.decode()
        reglas = {f["regla_cantidad"] for f in resultado_guardado.resultado["reorder"]
                  if f["ordenar"] == "SI" and f.get("regla_cantidad")}
        assert reglas, "El CSV de ejemplo debería dejar productos en alerta"
        for regla in reglas:
            assert regla in html


class TestPoliticaDeAdminesC4:
    DATOS = {"nombre": "Nuevo Admin", "username": "nuevo_admin", "email": "na@x.co",
             "password": "secreto1", "rol": "admin"}

    def test_pantalla_de_usuarios_declara_que_admin_puede_crear_admin(self):
        plantilla = _leer("templates/usuarios/usuarios.html")
        assert "Un admin puede crear otras cuentas de admin dentro de su misma empresa" in plantilla

    def test_la_pantalla_renderizada_muestra_la_politica(self, admin_a):
        html = cliente_de(admin_a).get("/usuarios/nuevo").content.decode()
        assert "Un admin puede crear otras cuentas de admin dentro de su misma empresa" in html

    def test_admin_crea_admin_en_su_propia_empresa(self, admin_a):
        r = cliente_de(admin_a).post("/usuarios/nuevo", self.DATOS)
        assert r.status_code == 302
        nuevo = Usuario.objects.get(username="nuevo_admin")
        assert nuevo.rol == "admin"
        assert nuevo.empresa_id == admin_a.empresa_id

    def test_la_empresa_no_se_puede_elegir_desde_el_formulario(self, admin_a, admin_b):
        """Aunque el POST traiga la empresa de B (en cualquier nombre de
        campo), la cuenta queda en la empresa de quien la crea."""
        ajena = str(admin_b.empresa_id)
        cliente_de(admin_a).post("/usuarios/nuevo", {
            **self.DATOS, "empresa": ajena, "empresa_id": ajena,
        })
        assert Usuario.objects.get(username="nuevo_admin").empresa_id == admin_a.empresa_id
        assert not Usuario.objects.filter(empresa=admin_b.empresa, username="nuevo_admin").exists()

    def test_cada_admin_solo_lista_cuentas_de_su_empresa(self, admin_a, empleado_a, admin_b):
        html_a = cliente_de(admin_a).get("/usuarios/nuevo").content.decode()
        html_b = cliente_de(admin_b).get("/usuarios/nuevo").content.decode()
        assert "eva@x.co" in html_a and "beto@x.co" not in html_a
        assert "beto@x.co" in html_b and "eva@x.co" not in html_b and "ana@x.co" not in html_b

    def test_empleado_no_puede_crear_cuentas(self, empleado_a):
        r = cliente_de(empleado_a).post("/usuarios/nuevo", {**self.DATOS, "username": "intruso"})
        assert r.status_code == 302 and r["Location"] == "/dashboard"
        assert not Usuario.objects.filter(username="intruso").exists()

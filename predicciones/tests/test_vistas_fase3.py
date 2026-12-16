"""Pruebas de seguridad de las vistas de la fase 3 (no dependen de plantillas)."""

import pytest
from django.core.cache import cache
from django.test import Client

from predicciones.services.almacenamiento import carpeta_resultados
from usuarios.services import crear_usuario


@pytest.fixture(autouse=True)
def _entorno_rapido(settings):
    """Hasher barato (PBKDF2 hace lentos los tests y el límite de tasa usa
    ventanas de un minuto) y caché limpia entre pruebas."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    cache.clear()


@pytest.fixture
def admin_a(db):
    usuario, _ = crear_usuario("Ana", "ana", "ana@x.co", "secreto1", rol="admin")
    return usuario


@pytest.fixture
def admin_b(db):
    usuario, _ = crear_usuario("Beto", "beto", "beto@x.co", "secreto1", rol="admin")
    return usuario


@pytest.fixture
def empleado_a(admin_a):
    usuario, _ = crear_usuario("Eva", "eva", "eva@x.co", "secreto1", empresa=admin_a.empresa)
    return usuario


def _cliente(usuario):
    c = Client()
    c.force_login(usuario)
    return c


def test_descargar_sirve_archivo_propio(admin_a, settings, tmp_path):
    settings.RESULTADOS_DIR = tmp_path
    (carpeta_resultados(admin_a.empresa) / "predicciones.csv").write_bytes(b"a,b\n1,2\n")
    r = _cliente(admin_a).get("/descargar/predicciones.csv")
    assert r.status_code == 200
    assert b"".join(r.streaming_content) == b"a,b\n1,2\n"


@pytest.mark.parametrize("nombre", ["..%2F..%2Fdb.sqlite3", "%2Fetc%2Fpasswd", "..", "no_existe.csv"])
def test_descargar_traversal_es_404(admin_a, settings, tmp_path, nombre):
    settings.RESULTADOS_DIR = tmp_path
    assert _cliente(admin_a).get(f"/descargar/{nombre}").status_code == 404
    assert _cliente(admin_a).get(f"/imagenes/{nombre}").status_code == 404


def test_no_se_accede_a_archivos_de_otra_empresa(admin_a, admin_b, settings, tmp_path):
    settings.RESULTADOS_DIR = tmp_path
    (carpeta_resultados(admin_b.empresa) / "secreto.csv").write_bytes(b"x")
    ajena = f"{admin_b.empresa.id.hex}/secreto.csv"
    c = _cliente(admin_a)
    assert c.get("/descargar/secreto.csv").status_code == 404
    assert c.get(f"/descargar/..%2F{ajena.replace('/', '%2F')}").status_code == 404


def test_empleado_no_puede_descargar_ni_subir(empleado_a):
    c = _cliente(empleado_a)
    assert c.get("/descargar/predicciones.csv").status_code == 302
    assert c.post("/procesar").status_code == 302


def test_anonimo_redirige_a_login(db):
    r = Client().get("/descargar/x.csv")
    assert r.status_code == 302 and "/login" in r["Location"]


def test_procesar_solo_post(admin_a):
    assert _cliente(admin_a).get("/procesar").status_code == 405


def test_procesar_rechaza_archivo_grande(admin_a, settings):
    from django.core.files.uploadedfile import SimpleUploadedFile

    settings.MAX_UPLOAD_MB = 0
    r = _cliente(admin_a).post("/procesar", {"archivo": SimpleUploadedFile("v.csv", b"a,b\n")})
    assert r.status_code == 302 and r["Location"] == "/"


def test_logout_solo_post(admin_a):
    c = _cliente(admin_a)
    assert c.get("/logout").status_code == 405
    assert c.post("/logout").status_code == 302
    assert "_auth_user_id" not in c.session


def test_login_limita_a_10_por_minuto(db):
    c = Client()
    codigos = [c.post("/login", {"identificador": "x", "password": "y"}).status_code for _ in range(11)]
    assert codigos[:10] == [302] * 10
    assert codigos[10] == 429


def test_crear_usuario_queda_en_empresa_del_admin(admin_a):
    r = _cliente(admin_a).post("/usuarios/nuevo", {
        "nombre": "Nuevo", "username": "nuevo", "email": "n@x.co", "password": "secreto1", "rol": "empleado",
    })
    assert r.status_code == 302
    from usuarios.models import Usuario
    assert Usuario.objects.get(username="nuevo").empresa == admin_a.empresa

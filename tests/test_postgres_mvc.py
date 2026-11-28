from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app import create_app, database
from app.factories import crear_consulta_pagos
from app.models import afiliacion, cotizacion, registro_verificado
from app.models.alquiler import AlquilerModel
from app.models.carrito import LineaCarrito, ResumenCarrito
from app.models.categoria import CategoriaModel
from app.models.diagnostico import campos_del_proyecto
from app.models.empresa import EmpresaModel
from app.models.factura import FacturaModel
from app.models.factura_empresa import FacturaEmpresaModel
from app.models.maquinaria import MaquinariaModel
from app.models.pagos import PagosModel
from app.models.usuario import UsuarioModel
from app.repositories.pago_repository import PagoRepositorioSQL
from app.security import SESSION_COOKIE_NAME, firmar_sesion


def test_esquema_relaciones_y_mvc(motor_sql, monkeypatch):
    sitio = create_app()
    cliente = TestClient(sitio)
    assert cliente.get("/admin/diagnostico", follow_redirects=False).status_code in (302, 303, 401, 403)
    with database.transaccion() as db:
        admin = db.execute("SELECT id_usuario FROM administradores").fetchone()["id_usuario"]
    cliente.cookies.set(SESSION_COOKIE_NAME, firmar_sesion("administrador", admin))
    informe = cliente.get("/admin/diagnostico").json()["relacional"]
    assert informe["motor"] == motor_sql and informe["ok"] and informe["faltantes"] == []
    assert informe["tablas"] == 16 and informe["campos"] == len(campos_del_proyecto()) == 101

    enviados = {}
    monkeypatch.setattr("app.controllers.auth_controller.enviar_verificacion", lambda correo, token: enviados.update({correo: token}))
    for tipo, nombre, correo, doc in [("persona", "Diana", "d@example.org", "101010"),
                                      ("empresa", "Constructora", "e@example.org", "900.123.456-7")]:
        campos = ({"usuario": nombre, "cedula": doc, "telefono": "3001234567"} if tipo == "persona"
                  else {"nombre_empresa": nombre, "nit": doc, "direccion": "Calle 10"})
        respuesta = cliente.post("/registro/" + tipo, data={**campos, "correo": correo, "contrasena": "Secreto812345678!", "confirmar_contrasena": "Secreto812345678!"})
        assert respuesta.status_code == 200
        registro_verificado.confirmar(enviados[correo])
        with pytest.raises(ValueError):
            registro_verificado.confirmar(enviados[correo])
    persona = UsuarioModel.autenticar("d@example.org", "Secreto812345678!")
    empresa = EmpresaModel.autenticar("900123456-7", "Secreto812345678!")
    assert empresa.nit == "900123456" and empresa.direccion == "Calle 10"
    assert persona.telefono == "3001234567"
    afiliacion.solicitar(persona.id_usuario, empresa.id_empresa)
    afiliacion.resolver(empresa.id_empresa, persona.id_usuario, True)
    assert UsuarioModel.obtener_por_id(persona.id_usuario).id_empresa == empresa.id_empresa

    categoria = CategoriaModel.crear("Otra")
    m = MaquinariaModel.crear("Prueba", 120000.25, "TEST-PG", categoria.id_categoria, "Desc", "2 m³", "Modelo")
    importe = cliente.get(f"/api/maquinas/{m.id_maquinaria}/estimacion", params={"horas": 2}).json()
    assert importe == {"horas": 2, "total_linea": 240000.5}
    assert cliente.get(f"/maquina/{m.id_maquinaria}").status_code == 200
    c = cotizacion.registrar(m.id_maquinaria, "Diana", persona.correo, "3001000000", "Solicito cotización")
    assert c > 0
    a = AlquilerModel.crear("2026-01-01", persona.id_usuario, m.id_maquinaria, "2026-01-02")
    AlquilerModel.actualizar_estado_aprobacion(a.id_alquiler, "aprobado")
    assert AlquilerModel.obtener_por_id(a.id_alquiler).estado_aprobacion == "aprobado"
    assert FacturaModel.crear("F-001", persona.cedula, "PSE", 240000.5, 45600.1, a.id_alquiler).costo == 240000.5
    assert FacturaEmpresaModel.crear(empresa.nit, empresa.correo, "PSE", 240000.5, a.id_alquiler, empresa.id_empresa).id_empresa == empresa.id_empresa
    with pytest.raises(database.ERRORES_INTEGRIDAD):
        AlquilerModel.crear("2026-01-01", persona.id_usuario, -50)
    with pytest.raises(database.ERRORES_INTEGRIDAD):
        UsuarioModel.crear_persona_natural("Repetida", "Secreto812345678!", persona.cedula, "otra@example.org")
    assert UsuarioModel.autenticar("Repetida", "Secreto812345678!") is None
    with database.transaccion() as db:
        assert db.execute("SELECT 1 FROM usuarios WHERE nombre=?", ("Repetida",)).fetchone() is None
    MaquinariaModel.eliminar(m.id_maquinaria)
    assert cliente.get(f"/api/maquinas/{m.id_maquinaria}/estimacion?horas=2").status_code == 404
    with pytest.raises(LookupError):
        cotizacion.registrar(m.id_maquinaria, "Diana", persona.correo, "3001000000", "Otra")
    database.init_db()
    assert FacturaModel.listar_por_cedula(persona.cedula)[0].numero == "F-001"


def test_pedido_concurrente_y_privacidad(motor_sql):
    from types import SimpleNamespace
    categoria = CategoriaModel.crear("Equipo")
    equipo = MaquinariaModel.crear("M", 30000000, "ALTA", categoria.id_categoria)
    resumen = ResumenCarrito([LineaCarrito(equipo, 2)])
    sesion = {"tipo": "persona_natural", "id": 5, "nombre": "Comprador"}
    repositorio = PagoRepositorioSQL()
    pagos = PagosModel(repositorio, SimpleNamespace(ambiente="test"))
    with ThreadPoolExecutor(max_workers=3) as hilo:
        pedidos = list(hilo.map(lambda _: pagos.preparar(sesion, "p@example.org", resumen), range(6)))
    referencias = {p["referencia"] for p in pedidos}
    assert len(referencias) == 1
    p = pedidos[0]
    assert p["total_centavos"] == 7140000000
    consulta = crear_consulta_pagos()
    with pytest.raises(LookupError):
        consulta.obtener_visible(p["referencia"], {**sesion, "tipo": "empresa"})
    assert consulta.historial(sesion)[0]["referencia"] == p["referencia"]
    datos = {"id": "prueba", "status": "APPROVED", "payment_method_type": "PSE"}
    repositorio.actualizar(p["referencia"], datos, 123)
    assert consulta.lineas_pagadas(p["referencia"], sesion)[0]["horas"] == 2
    assert repositorio.actualizar(p["referencia"], {**datos, "status": "PENDING"}, 124)["estado"] == "APPROVED"


def test_limites_mvc():
    import ast
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[1] / "app"
    for carpeta, prohibidos in {
        "controllers": ("app.database", "app.repositories", "app.documentos.store", "sqlite3", "psycopg", "pymongo"),
        "models": ("fastapi", "starlette", "app.controllers", "app.views"),
        "views": ("app.controllers", "app.database", "app.repositories", "app.factories", "pymongo", "psycopg", "sqlite3"),
        "repositories": ("app.controllers", "app.views", "fastapi", "starlette"),
    }.items():
        for archivo in (raiz / carpeta).rglob("*.py"):
            for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
                modulos = []
                if isinstance(nodo, ast.ImportFrom):
                    modulos = [nodo.module or ""]
                elif isinstance(nodo, ast.Import):
                    modulos = [n.name for n in nodo.names]
                for modulo in modulos:
                    assert not any(modulo == p or modulo.startswith(p + ".") for p in prohibidos), (archivo.name, modulo)


def test_reinicio_conserva_catalogo_postgres_existente(postgres):
    from app.seed import seed_demo_data
    database.init_db()
    categoria = CategoriaModel.crear("Personalizada")
    MaquinariaModel.crear("Equipo propio", 35000, "PRO-1", categoria.id_categoria)
    seed_demo_data()
    seed_demo_data()
    assert [m.placa for m in MaquinariaModel.listar()] == ["PRO-1"]

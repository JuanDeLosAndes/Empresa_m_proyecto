from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from app import create_app
from app.controllers import auth_controller
from app.models.empresa import EmpresaModel
from app.models.usuario import UsuarioModel

CLAVE = "ClaveOriginal!"


def entrar(app, correo, clave=CLAVE):
    cliente = TestClient(app)
    r = cliente.post("/login", headers={"Accept": "application/json"},
                     data={"identificador": correo, "contrasena": clave})
    assert r.is_success
    return cliente


@pytest.mark.parametrize("tipo,campos", [
    ("persona", {"usuario": "Ana", "cedula": "7123"}),
    ("empresa", {"nombre_empresa": "Taller", "nit": "900123456"}),
])
def test_registro_requiere_confirmacion_en_servidor(motor_sql, monkeypatch, tipo, campos):
    cliente = TestClient(create_app())
    envio = Mock()
    monkeypatch.setattr(auth_controller, "enviar_verificacion", envio)
    for extra in ({}, {"confirmar_contrasena": "Distinta!"}):
        r = cliente.post("/registro/" + tipo, headers={"Accept": "application/json"},
                         data={**campos, "correo": "qa@example.org", "contrasena": CLAVE, **extra})
        assert r.status_code == 400 and r.json()["campo"] == "confirmar_contrasena"
    envio.assert_not_called()


@pytest.mark.parametrize("empresa", [True, False])
def test_ajustes_son_del_titular_y_requieren_clave_actual(motor_sql, empresa):
    app = create_app()
    correo = "titular@example.org"
    if empresa:
        EmpresaModel.crear("Equipo", "900123456", correo, CLAVE)
    else:
        UsuarioModel.crear_persona_natural("Persona", CLAVE, "7123", correo)
        UsuarioModel.crear_persona_natural("Ocupado", CLAVE, "7124", "otro@example.org")
    cliente = entrar(app, correo)
    visitante = TestClient(app)
    for ruta in ("/configuracion", "/mi-empresa"):
        respuesta = visitante.get(ruta, follow_redirects=False)
        assert respuesta.status_code == 303
        assert respuesta.headers["location"] == "/?acceso=login"
    assert visitante.patch("/api/cuenta/nombre", json={"nombre": "Nuevo", "actual": CLAVE}).status_code == 401
    assert cliente.get("/configuracion").status_code == 200
    assert cliente.patch("/api/cuenta/nombre", json={"nombre": "Nuevo", "actual": "Incorrecta"}).status_code == 400
    if not empresa:
        assert cliente.patch("/api/cuenta/nombre", json={"nombre": "Ocupado", "actual": CLAVE}).status_code == 400
    assert cliente.patch("/api/cuenta/nombre", json={"nombre": "Nuevo", "actual": CLAVE}).is_success
    datos = {"actual": CLAVE, "contrasena": "NuevaClave!"}
    assert cliente.patch("/api/cuenta/contrasena", json={**datos, "confirmar_contrasena": "Distinta!"}).status_code == 400
    assert cliente.patch("/api/cuenta/contrasena", json={**datos, "confirmar_contrasena": "NuevaClave!"}).is_success
    assert TestClient(app).post("/login", headers={"Accept": "application/json"},
                                data={"identificador": correo, "contrasena": CLAVE}).status_code == 401
    sesion = entrar(app, correo if empresa else "Nuevo", "NuevaClave!")
    assert "Configuración de Nuevo" in sesion.get("/configuracion").text


def test_invitar_responder_retirar_y_salir(motor_sql):
    app = create_app()
    e = EmpresaModel.crear("Taller", "900123456", "taller@example.org", CLAVE)
    EmpresaModel.crear("Segunda", "900123457", "segunda@example.org", CLAVE)
    u = UsuarioModel.crear_persona_natural("Ana", CLAVE, "7123", "ana@example.org")
    UsuarioModel.crear_persona_natural("Otra", CLAVE, "8123", "otra@example.org")
    persona, otra, empresa, segunda = [entrar(app, n + "@example.org") for n in ("ana", "otra", "taller", "segunda")]
    invitar = "/api/empresa/invitaciones"
    responder = f"/api/cuenta/invitaciones/{e.id_empresa}"
    retirar = f"/api/empresa/integrantes/{u.id_usuario}"
    correo = {"correo": "ana@example.org"}
    assert persona.post(invitar, json=correo).status_code == 403
    for aceptar in (False, True):
        assert empresa.post(invitar, json=correo).status_code == 201
        assert empresa.post(invitar, json=correo).status_code == 409
        assert otra.patch(responder, json={"aceptar": True}).status_code == 404
        assert persona.patch(responder, json={"aceptar": aceptar}).is_success
    assert segunda.delete(retirar).status_code == 404
    assert empresa.delete(retirar).is_success
    assert persona.post("/api/empresa/solicitudes", json={"id_empresa": e.id_empresa}).is_success
    assert empresa.patch(f"/api/empresa/solicitudes/{u.id_usuario}", json={"aceptar": True}).is_success
    assert persona.delete("/api/cuenta/empresa").is_success
    assert UsuarioModel.obtener_por_id(u.id_usuario).id_empresa is None
    assert entrar(app, "ana@example.org").get("/configuracion").is_success

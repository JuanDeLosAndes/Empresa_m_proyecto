import asyncio
import os
import re
import socket
from io import BytesIO
from threading import Thread
from unittest.mock import Mock
from urllib.parse import urlencode

import pytest
import uvicorn
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from app import create_app, database
from app.controllers import auth_controller
from app.models.usuario import UsuarioModel
from app.models.empresa import EmpresaModel
from app.models.maquinaria import MaquinariaModel
from app.factories import crear_galeria_maquina


CORREO = "cliente.qa@example.org"
CLAVE = "MaquinaQA12345678!"


@pytest.fixture(scope="module")
def navegador():
    with sync_playwright() as motor:
        visible = os.getenv("MSPS_QA_VISIBLE") == "1"
        browser = motor.chromium.launch(
            headless=not visible,
            slow_mo=350 if visible else 0,
            ignore_default_args=["--disable-back-forward-cache"],
        )
        yield browser
        browser.close()


@pytest.fixture
def pagina(navegador, tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "funcionamiento.db")
    monkeypatch.setattr(database.Database, "_instance", None)
    app = create_app()
    with socket.socket() as puerto:
        puerto.bind(("127.0.0.1", 0))
        puerto.listen()
        servidor = uvicorn.Server(uvicorn.Config(
            app,
            log_level="error",
            timeout_keep_alive=1,
            timeout_graceful_shutdown=3,
        ))

        def ejecutar_servidor():
            # Este bucle pertenece solo al servidor HTTP del hilo.
            # Playwright conserva el bucle que necesita para su propio proceso.
            asyncio.run(
                servidor.serve(sockets=[puerto]),
                loop_factory=asyncio.SelectorEventLoop,
            )

        hilo = Thread(target=ejecutar_servidor, daemon=True)
        hilo.start()
        try:
            url = f"http://127.0.0.1:{puerto.getsockname()[1]}"
            with navegador.new_context(base_url=url) as contexto:
                yield contexto.new_page()
        finally:
            servidor.should_exit = True
            hilo.join(timeout=10)
            if hilo.is_alive():
                servidor.force_exit = True
                hilo.join(timeout=5)
            assert not hilo.is_alive(), "El servidor de pruebas sigue abierto después del cierre."


def crear_cliente():
    UsuarioModel.crear_persona_natural("Cliente QA", CLAVE, "1020304050", CORREO)


def ingresar(pagina, clave):
    pagina.wait_for_load_state("domcontentloaded")
    panel = pagina.locator('[data-auth-panel="login"]')
    if not panel.is_visible():
        pagina.get_by_role("navigation").get_by_role("button", name="Iniciar sesión").click()
    panel.locator('[name="identificador"]').fill(CORREO)
    panel.locator('[name="contrasena"]').fill(clave)
    panel.get_by_role("button", name="Ingresar").click()


def abrir_excavadora(pagina):
    pagina.goto("/maquinas")
    pagina.get_by_placeholder("Buscar máquina...").fill("320D")
    pagina.locator(".maquinas-card").filter(has_text="Caterpillar 320D").click()
    pagina.wait_for_url(re.compile(r"/maquina/\d+$"), wait_until="load")
    expect(pagina.get_by_role("button", name="Agregar al carrito")).to_be_visible()


def test_registro_confirmacion_y_primer_ingreso(pagina, monkeypatch):
    correo = Mock()
    monkeypatch.setattr(auth_controller, "enviar_verificacion", correo)
    pagina.goto("/")
    pagina.get_by_role("navigation").get_by_role("button", name="Registrarse").click()
    pagina.get_by_role("button", name="Persona natural").click()
    form = pagina.locator('form[action="/registro/persona"]')
    for campo, valor in dict(cedula="1020304050", usuario="Cliente QA", correo=CORREO, contrasena=CLAVE).items():
        form.locator(f'[name="{campo}"]').fill(valor)
    repetir = form.get_by_label("Confirmar contraseña")
    repetir.fill("Distinta!")
    expect(repetir).to_have_attribute("aria-invalid", "true")
    expect(form.get_by_text("Las dos contraseñas deben coincidir.")).to_be_visible()
    form.get_by_role("button", name="Crear cuenta").click()
    correo.assert_not_called()
    repetir.fill(CLAVE)
    form.get_by_role("button", name="Crear cuenta").click()
    expect(pagina.locator("#aviso-correo")).to_be_visible()
    correo.assert_called_once()
    destinatario, token = correo.call_args.args
    assert destinatario == CORREO
    pagina.goto("/verificar-correo?" + urlencode({"token": token}))
    pagina.get_by_role("button", name="Confirmar mi correo").click()
    expect(pagina.get_by_text("Cuenta creada. Ya puedes iniciar sesión.")).to_be_visible()
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()


def test_login_incorrecto_reintento_y_cierre_de_sesion(pagina):
    crear_cliente()
    pagina.goto("/maquinas")
    ingresar(pagina, "Equivocada!")
    expect(pagina.locator('[data-auth-panel="login"] [data-estado]')).to_have_text("Usuario o contraseña incorrectos.")
    assert pagina.request.get("/api/verificar-login").json() == {"logueado": False}
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()
    pagina.once("dialog", lambda dialogo: dialogo.accept())
    pagina.get_by_role("button", name="Cerrar sesión").click()
    expect(pagina.get_by_role("navigation").get_by_role("button", name="Iniciar sesión")).to_be_visible()
    assert pagina.request.get("/api/verificar-login").json() == {"logueado": False}


def test_visitante_necesita_login_para_agregar(pagina):
    abrir_excavadora(pagina)
    detalle = pagina.url
    pagina.get_by_role("button", name="Agregar al carrito").click()
    expect(pagina.locator('[data-auth-panel="login"]')).to_be_visible()
    expect(pagina).to_have_url(detalle)
    assert pagina.request.get("/api/carrito/cantidad").json()["cantidad"] == 0


def test_carrito_agregar_por_dia_editar_horas_y_eliminar(pagina):
    crear_cliente()
    abrir_excavadora(pagina)
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()
    pagina.wait_for_load_state("domcontentloaded")
    detalle = pagina.locator(".detalle-cantidad")
    expect(detalle.get_by_role("spinbutton")).to_have_count(2)
    detalle.get_by_label("Días", exact=True).fill("1")
    detalle.get_by_label("Horas", exact=True).fill("0")
    expect(detalle.locator("[data-dias]")).to_have_value("1")
    expect(detalle.locator("[data-horas]")).to_have_value("0")
    expect(pagina.locator(".precio-valor")).to_have_text(re.compile(r"2[.,]040[.,]000 COP/día"))
    detalle.locator("[data-horas]").fill("24")
    detalle.locator("[data-horas]").press("Tab")
    expect(detalle.locator("[data-dias]")).to_have_value("2")
    expect(detalle.locator("[data-horas]")).to_have_value("0")
    detalle.locator("[data-horas]").fill("3")
    expect(pagina.locator("#total-estimado")).to_have_text(re.compile(r"4[.,]335[.,]000 COP"))
    pagina.get_by_role("button", name="Agregar al carrito").click()
    linea = pagina.locator(".carrito-item")
    expect(linea).to_have_count(1)
    expect(linea).to_contain_text("Caterpillar 320D")
    expect(linea.locator("[data-dias]")).to_have_value("2")
    expect(linea.locator("[data-horas]")).to_have_value("3")
    expect(pagina.locator("#subtotal")).to_have_text(re.compile(r"4[.,]335[.,]000"))
    linea.locator("[data-horas]").fill("25")
    linea.locator("[data-horas]").press("Tab")
    expect(pagina.locator("#estado-carrito")).to_contain_text("73 h.")
    expect(linea.locator("[data-dias]")).to_have_value("3")
    expect(linea.locator("[data-horas]")).to_have_value("1")
    expect(pagina.locator("#total")).to_have_text(re.compile(r"7[.,]383[.,]950"))
    pagina.reload()
    expect(linea.locator("[data-dias]")).to_have_value("3")
    expect(linea.locator("[data-horas]")).to_have_value("1")
    linea.locator("[data-dias]").fill("0")
    linea.locator("[data-horas]").fill("0")
    linea.locator("[data-horas]").press("Tab")
    expect(linea.locator("[data-error-duracion]")).to_contain_text("El total debe estar entre")
    linea.locator("[data-horas]").fill("3")
    pagina.get_by_role("button", name="Proceder al pago").click()
    expect(pagina).to_have_url(re.compile(r"/checkout$"))
    expect(pagina.locator(".pago-linea").first).to_contain_text("3 horas")
    expect(pagina.locator(".pago-total")).to_contain_text(re.compile(r"303[.,]450"))
    pagina.get_by_role("link", name="Volver al carrito").click()
    expect(linea.locator("[data-horas]")).to_have_value("3")
    pagina.once("dialog", lambda dialogo: dialogo.accept())
    linea.get_by_role("button", name="Eliminar").click()
    expect(pagina.get_by_text("Tu carrito está vacío")).to_be_visible()
    assert pagina.request.get("/api/carrito/cantidad").json()["cantidad"] == 0


def test_recuperar_clave_y_volver_a_ingresar(pagina, monkeypatch):
    crear_cliente()
    correo = Mock()
    monkeypatch.setattr(auth_controller, "enviar_recuperacion", correo)
    pagina.goto("/")
    pagina.get_by_role("navigation").get_by_role("button", name="Iniciar sesión").click()
    pagina.get_by_role("link", name="¿Olvidaste tu contraseña?").click()
    form = pagina.locator('form[action="/recuperar"]')
    form.locator('[name="correo"]').fill(CORREO)
    form.get_by_role("button", name="Enviar enlace").click()
    expect(pagina.locator("#aviso-correo")).to_be_visible()
    correo.assert_called_once()
    destinatario, token = correo.call_args.args
    assert destinatario == CORREO
    pagina.goto("/restablecer?" + urlencode({"token": token}))
    nueva = "NuevaClaveQA!"
    pagina.get_by_label("Nueva contraseña").fill(nueva)
    pagina.get_by_role("button", name="Guardar contraseña").click()
    expect(pagina.get_by_role("status").filter(has_text="Tu contraseña se actualizó")).to_be_visible()
    ingresar(pagina, CLAVE)
    expect(pagina.locator('[data-auth-panel="login"] [data-estado]')).to_contain_text("incorrectos")
    ingresar(pagina, nueva)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()


def test_ficha_nocturna_y_login_sin_recarga_en_movil(pagina):
    pagina.set_viewport_size({"width": 390, "height": 844})
    pagina.emulate_media(color_scheme="light")
    abrir_excavadora(pagina)
    raiz = pagina.locator("html")
    pagina.get_by_role("button", name="Modo noche").click()
    expect(raiz).to_have_attribute("data-tema", "noche")
    pagina.reload()
    expect(raiz).to_have_attribute("data-tema", "noche")

    celda = pagina.locator(".ficha-tabla td").first
    expect(celda).to_be_visible()
    fondo, tinta = celda.evaluate("""elemento => {
        const estilo = getComputedStyle(elemento);
        return [estilo.backgroundColor, estilo.color];
    }""")
    # En la ficha nocturna se espera una superficie oscura opaca y un texto claro.
    assert fondo.startswith("rgb(") and max(map(int, re.findall(r"\d+", fondo))) < 128, fondo
    assert min(map(int, re.findall(r"\d+", tinta))) > 180, tinta
    assert raiz.evaluate("el => el.scrollWidth <= window.innerWidth")

    # El mismo objeto JS solo existe mientras siga abierto el documento original.
    documento = pagina.evaluate_handle("document")
    pagina.get_by_role("button", name="Agregar al carrito").click()
    expect(pagina.locator('[data-auth-panel="login"]')).to_be_visible()
    assert documento.evaluate("anterior => anterior === document")

def test_jcb_carrito_muestra_referencia_y_luego_su_portada(pagina):
    crear_cliente()
    jcb = next(m for m in MaquinariaModel.listar() if m.placa == "MSP-003")
    otra = MaquinariaModel.crear("A Retro QA", 70000, "QA-REF", jcb.id_categoria)
    foto = BytesIO()
    Image.new("RGB", (80, 60), "orange").save(foto, "JPEG")
    galeria = crear_galeria_maquina()
    galeria.subir(otra, [("referencia.jpg", foto.getvalue())])

    pagina.goto("/maquinas")
    tarjeta = pagina.locator(".maquinas-card").filter(has_text="JCB 3CX")
    referencia = tarjeta.locator("img").get_attribute("src")
    assert referencia.startswith("/media/maquinas/")
    tarjeta.click()
    pagina.wait_for_url(re.compile(r"/maquina/\d+$"), wait_until="load")
    expect(pagina.locator(".detalle-img-main")).to_have_attribute("src", referencia)
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()
    pagina.get_by_role("button", name="Agregar al carrito").click()
    imagen = pagina.locator("[data-foto-carrito]")
    expect(imagen).to_have_attribute("src", referencia)
    pagina.wait_for_function("document.querySelector('[data-foto-carrito]')?.naturalWidth > 0")
    expect(pagina.locator(".carrito-foto small")).to_have_text("Imagen de referencia de la categoría")

    galeria.subir(jcb, [("jcb.jpg", foto.getvalue())])
    propia = "/media/maquinas/" + galeria.fotos_de(jcb)[0].archivo
    pagina.reload()
    expect(imagen).to_have_attribute("src", propia)
    pagina.wait_for_function("document.querySelector('[data-foto-carrito]')?.naturalWidth > 0")
    expect(pagina.locator(".carrito-foto small")).to_be_hidden()

    # Si falla el archivo propio, el navegador intenta la referencia antes del marcador.
    pagina.route("**" + propia, lambda ruta: ruta.fulfill(status=404, body=""))
    pagina.reload()
    expect(imagen).to_have_attribute("src", referencia)
    pagina.wait_for_function("document.querySelector('[data-foto-carrito]')?.naturalWidth > 0")
    expect(pagina.locator(".carrito-foto small")).to_be_visible()


def test_configuracion_personal_desde_tuerca_en_movil(pagina):
    crear_cliente()
    pagina.set_viewport_size({"width": 390, "height": 844})
    pagina.goto("/")
    ingresar(pagina, CLAVE)
    pagina.get_by_role("link", name="Configuración de Cliente QA").click()
    expect(pagina.get_by_role("heading", name="Configuración", exact=True)).to_be_visible()
    perfil = pagina.locator("#perfil")
    perfil.get_by_label("Nombre", exact=True).fill("Nuevo usuario QA")
    perfil.get_by_label("Contraseña actual").fill(CLAVE)
    perfil.get_by_role("button", name="Guardar nombre").click()
    expect(perfil.get_by_role("status")).to_have_text("Nombre actualizado.")
    expect(pagina.get_by_role("link", name="Configuración de Nuevo usuario QA")).to_be_visible()
    seguridad = pagina.locator("#seguridad")
    seguridad.get_by_label("Contraseña actual").fill(CLAVE)
    seguridad.get_by_label("Nueva contraseña").fill("ActualizadaQA!")
    seguridad.get_by_label("Confirmar contraseña").fill("ActualizadaQA!")
    seguridad.get_by_role("button", name="Guardar contraseña").click()
    expect(seguridad.get_by_role("status")).to_have_text("Contraseña actualizada.")
    assert pagina.locator("html").evaluate("el => el.scrollWidth <= window.innerWidth")


def test_empresa_invita_y_persona_acepta_desde_configuracion(pagina):
    crear_cliente()
    correo_empresa = "taller.qa@example.org"
    EmpresaModel.crear("Taller QA", "900123456", correo_empresa, CLAVE)

    def abrir_ajustes(correo):
        login = pagina.request.post("/login", form={"identificador": correo, "contrasena": CLAVE},
                                    headers={"Accept": "application/json"})
        assert login.ok
        pagina.goto("/configuracion")

    abrir_ajustes(correo_empresa)
    pagina.get_by_label("Correo de la cuenta personal").fill(CORREO)
    pagina.get_by_role("button", name="Enviar invitación").click()
    expect(pagina.locator("#invitar [role=status]")).to_contain_text("Invitación enviada")
    abrir_ajustes(CORREO)
    pagina.get_by_role("button", name="Aceptar invitación").click()
    expect(pagina.locator("#afiliacion")).to_contain_text("Perteneces a Taller QA")
    abrir_ajustes(correo_empresa)
    expect(pagina.locator("#integrantes")).to_contain_text("Cliente QA")
    pagina.once("dialog", lambda dialogo: dialogo.accept())
    pagina.get_by_role("button", name="Retirar de la empresa").click()
    expect(pagina.locator("#integrantes")).to_contain_text("Todavía no hay integrantes")


def test_atras_despues_de_quitar_ultima_maquina(pagina):
    crear_cliente()
    abrir_excavadora(pagina)
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()
    pagina.get_by_role("button", name="Agregar al carrito").click()
    expect(pagina.locator(".carrito-item")).to_have_count(1)
    pagina.goto("/maquinas")
    contador = pagina.locator("#carrito-contador")
    expect(contador).to_be_visible()
    expect(contador).to_have_text("1")
    pagina.locator("a.carrito-flotante").click()
    pagina.once("dialog", lambda dialogo: dialogo.accept())
    pagina.get_by_role("button", name="Eliminar").click()
    expect(pagina.get_by_text("Tu carrito está vacío")).to_be_visible()
    pagina.go_back()
    expect(pagina).to_have_url(re.compile(r"/maquinas$"))
    expect(contador).to_have_text("0")
    expect(contador).to_be_hidden()


@pytest.mark.parametrize("ruta", ["/maquinas", "/configuracion"])
def test_atras_despues_de_cerrar_sesion(pagina, ruta):
    crear_cliente()
    pagina.goto("/")
    ingresar(pagina, CLAVE)
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_be_visible()
    pagina.goto(ruta)
    pagina.once("dialog", lambda dialogo: dialogo.accept())
    pagina.get_by_role("button", name="Cerrar sesión").click()
    expect(pagina).to_have_url(re.compile(r"/$"))
    pagina.go_back()
    nav = pagina.get_by_role("navigation", name="Navegación principal")
    expect(nav.get_by_role("button", name="Iniciar sesión", exact=True)).to_be_visible()
    expect(nav.get_by_role("button", name="Registrarse", exact=True)).to_be_visible()
    expect(pagina.get_by_role("link", name="Configuración de Cliente QA")).to_have_count(0)
    if ruta == "/configuracion":
        expect(pagina.locator('[data-auth-panel="login"]')).to_be_visible()

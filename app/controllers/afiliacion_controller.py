from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from app.views.builders import PageContextBuilder
from fastapi.responses import RedirectResponse
from app.controllers.dependencias import exigir_sesion
from app.controllers.sesion import obtener_sesion_actual
from app.models import afiliacion, configuracion_cuenta
from app.models.credenciales import CampoInvalido
from app.views.templating import templates

router = APIRouter()


def persona(sesion=Depends(exigir_sesion)):
    if sesion["tipo"] != "persona_natural":
        raise HTTPException(403, "Se requiere una cuenta personal")
    return sesion


def empresa(sesion=Depends(exigir_sesion)):
    if sesion["tipo"] != "empresa":
        raise HTTPException(403, "Se requiere una cuenta de empresa")
    return sesion


class Destino(BaseModel):
    id_empresa: int = Field(gt=0)


class Decision(BaseModel):
    aceptar: bool


def ejecutar(operacion, *args):
    try:
        operacion(*args)
    except CampoInvalido as error:
        raise HTTPException(400, str(error)) from None
    except afiliacion.RegistroNoEncontrado as error:
        raise HTTPException(404, str(error))
    except afiliacion.SolicitudEnConflicto as error:
        raise HTTPException(409, str(error))
    return {"status": "ok"}


@router.get("/configuracion")
@router.get("/mi-empresa")
def panel(request: Request, sesion=Depends(obtener_sesion_actual)):
    if sesion is None:
        return RedirectResponse("/?acceso=login", status_code=303, headers={"Cache-Control": "no-store"})
    if sesion["tipo"] == "empresa":
        datos = afiliacion.panel_empresa(sesion["id"])
    elif sesion["tipo"] == "persona_natural":
        datos = afiliacion.panel_persona(sesion["id"])
    else:
        raise HTTPException(403, "Se requiere una cuenta personal o de empresa")
    ajustes = request.url.path == "/configuracion"
    titulo = "Configuración" if ajustes else "Mi empresa"
    contexto = PageContextBuilder().with_title(titulo + " · MSPS").with_sesion(sesion).build()
    return templates.TemplateResponse(request, "mi_empresa.html", {**contexto, **datos, "ajustes": ajustes},
                                      headers={"Cache-Control": "no-store"})


@router.post("/api/empresa/solicitudes", status_code=201)
def solicitar(datos: Destino, sesion=Depends(persona)):
    return ejecutar(afiliacion.solicitar, sesion["id"], datos.id_empresa)


@router.patch("/api/empresa/solicitudes/{id_usuario}")
def resolver(id_usuario: int, datos: Decision, sesion=Depends(empresa)):
    return ejecutar(afiliacion.resolver, sesion["id"], id_usuario, datos.aceptar)


@router.delete("/api/empresa/integrantes/{id_usuario}")
def retirar(id_usuario: int, sesion=Depends(empresa)):
    return ejecutar(afiliacion.retirar, sesion["id"], id_usuario)


class Invitacion(BaseModel):
    correo: str


class EdicionNombre(BaseModel):
    nombre: str
    actual: str


class EdicionClave(BaseModel):
    actual: str
    contrasena: str
    confirmar_contrasena: str


def titular(sesion=Depends(exigir_sesion)):
    if sesion["tipo"] not in ("empresa", "persona_natural"):
        raise HTTPException(403, "Se requiere una cuenta personal o de empresa")
    return sesion


@router.patch("/api/cuenta/nombre")
def cambiar_nombre(datos: EdicionNombre, sesion=Depends(titular)):
    return ejecutar(configuracion_cuenta.cambiar_nombre, sesion["tipo"], sesion["id"], datos.nombre, datos.actual)


@router.patch("/api/cuenta/contrasena")
def cambiar_clave(datos: EdicionClave, sesion=Depends(titular)):
    return ejecutar(configuracion_cuenta.cambiar_clave, sesion["tipo"], sesion["id"], datos.actual,
                    datos.contrasena, datos.confirmar_contrasena)


@router.delete("/api/cuenta/empresa")
def salir(sesion=Depends(persona)):
    return ejecutar(afiliacion.salir, sesion["id"])


@router.post("/api/empresa/invitaciones", status_code=201)
def invitar(datos: Invitacion, sesion=Depends(empresa)):
    return ejecutar(afiliacion.invitar, sesion["id"], datos.correo)


@router.patch("/api/cuenta/invitaciones/{id_empresa}")
def responder(id_empresa: int, datos: Decision, sesion=Depends(persona)):
    return ejecutar(afiliacion.responder_invitacion, sesion["id"], id_empresa, datos.aceptar)

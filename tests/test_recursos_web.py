from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app import create_app, factories
from app.documentos.store import get_mongo_database
from app.models.recursos_web import RECURSOS, RecursoWeb
from app.repositories.recurso_web_repository import RecursosWebMongo


@pytest.fixture
def lote(monkeypatch):
    datos = b"imagen de prueba"
    huella = sha256(datos).hexdigest()
    recurso = RecursoWeb("demo.webp", "image/webp", len(datos), huella, huella)
    ruta = "hero/prueba.png"
    monkeypatch.setitem(RECURSOS, ruta, recurso)
    factories.leer_imagen_web.cache_clear()
    yield ruta, datos, recurso, RecursosWebMongo(get_mongo_database())
    factories.leer_imagen_web.cache_clear()


def test_imagen_desde_mongo_y_respuestas_http(lote, monkeypatch):
    ruta, datos, recurso, repo = lote
    url = "/static/images/" + ruta
    with TestClient(create_app()) as cliente:
        assert cliente.get(url).status_code == 503
        repo.guardar(recurso, datos)
        assert repo.coleccion.count_documents({}) == 1
        r = cliente.get(url)
        assert r.status_code == 200 and r.content == datos
        assert r.headers["content-type"] == "image/webp"
        assert "max-age=" in r.headers["cache-control"]
        def lectura_inesperada(*args):
            raise AssertionError("La segunda petición debería usar la caché")
        monkeypatch.setattr(RecursosWebMongo, "leer", lectura_inesperada)
        assert cliente.get(url).content == datos
        assert cliente.get(url, headers={"If-None-Match": "W/" + r.headers["etag"]}).status_code == 304
        cabeza = cliente.head(url)
        assert cabeza.status_code == 200 and not cabeza.content
        assert int(cabeza.headers["content-length"]) == len(datos)
        assert cliente.get("/static/images/desconocida.jpg").status_code == 404
        assert cliente.get("/static/css/style.css").status_code == 200

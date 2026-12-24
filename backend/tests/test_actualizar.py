"""«Buscar actualizaciones» con un transporte falso: sin red."""

from __future__ import annotations

import io
import json
import time
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest
from fastapi.testclient import TestClient

from app import actualizar
from app.main import create_app

BASE = "http://127.0.0.1:8765"
ORIGIN = {"Origin": BASE}
PAGINA = "https://github.com/KamenDeku/MD-Time/releases/tag/"


@pytest.fixture
def github(monkeypatch):
    """``responder`` puede ser un dict, bytes o una excepción; ``peticiones`` guarda lo enviado."""

    class Falso:
        responder: object = {"tag_name": "v1.10.0"}
        peticiones: list = []

        def __call__(self, peticion, timeout):
            self.peticiones.append((peticion, timeout))
            if isinstance(self.responder, BaseException):
                raise self.responder
            cuerpo = self.responder
            return io.BytesIO(cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode())

    falso = Falso()
    falso.peticiones = []
    monkeypatch.setattr(actualizar, "abrir", falso)
    monkeypatch.setattr("app.desktop.__version__", "1.9.0")
    return falso


def client(tmp_path, monkeypatch, desktop: bool = True) -> TestClient:
    if desktop:
        monkeypatch.setenv("MUSICA_ESCRITORIO", "1")
    else:
        monkeypatch.delenv("MUSICA_ESCRITORIO", raising=False)
    app = create_app(data_dir=tmp_path / "datos", local_dir=tmp_path / "musica", dist_dir=tmp_path / "nada")
    return TestClient(app, base_url=BASE)


def buscar(api: TestClient, headers=ORIGIN, body=None):
    return api.post("/api/desktop/update", json={} if body is None else body, headers=headers)


def test_version_nueva_con_enlace_propio_y_sin_identificar(tmp_path, monkeypatch, github):
    github.responder = {"tag_name": "v1.10.0", "html_url": "https://malo.example/x"}
    with client(tmp_path, monkeypatch) as api:
        assert github.peticiones == []  # nunca consulta sola
        response = buscar(api)
    assert response.json() == {"newer": True, "message": "Hay una versión nueva: 1.10.0", "url": PAGINA + "v1.10.0"}
    [(peticion, timeout)] = github.peticiones
    assert peticion.full_url == "https://api.github.com/repos/KamenDeku/MD-Time/releases/latest"
    assert peticion.data is None and timeout == actualizar.ESPERA
    assert dict(peticion.header_items()) == {"User-agent": "md-time", "Accept": "application/vnd.github+json"}


@pytest.mark.parametrize("tag", ["1.9.0", "v1.9", "v1.8.99"])
def test_igual_o_anterior(tmp_path, monkeypatch, github, tag):
    github.responder = {"tag_name": tag}
    with client(tmp_path, monkeypatch) as api:
        assert buscar(api).json() == {"newer": False, "message": "Ya tienes la última versión."}


def error_http(code: int) -> HTTPError:
    return HTTPError(actualizar.CONSULTA, code, "x", Message(), io.BytesIO(b""))


@pytest.mark.parametrize(
    "responder", [{"tag_name": "v9.0.0", "draft": True}, {"tag_name": "v9.0.0", "prerelease": True}]
)
def test_sin_versiones_publicadas(tmp_path, monkeypatch, github, responder):
    github.responder = responder
    with client(tmp_path, monkeypatch) as api:
        assert buscar(api).json() == {"newer": False, "message": "Todavía no hay versiones publicadas."}


def test_404_manda_a_revisar_las_versiones_en_github(tmp_path, monkeypatch, github):
    """Un 404 (repositorio privado o sin versiones) ya no se presenta como «no hay versiones»."""
    github.responder = error_http(404)
    with client(tmp_path, monkeypatch) as api:
        response = buscar(api)
    assert response.status_code == 200
    assert response.json() == {
        "newer": False,
        "message": "No se pudo comprobar. Revisa las versiones en GitHub.",
        "url": "https://github.com/KamenDeku/MD-Time/releases",
    }


@pytest.mark.parametrize(
    "responder, texto",
    [
        (URLError("sin red"), "Revisa tu internet"),
        (TimeoutError(), "Revisa tu internet"),
        (error_http(403), "más consultas"),
        (error_http(429), "más consultas"),
        (error_http(500), "no pudo responder"),
        (error_http(302), "no pudo responder"),
        (b"<html>", "no se pudo leer"),
        (b"[]", "no se pudo leer"),
        (b" " * (actualizar.MAXIMO + 1), "no se pudo leer"),
        ({"tag_name": "v9.0.0/../../x"}, "número de la última versión"),
        ({"tag_name": "v9.0.0\n"}, "número de la última versión"),
        ({}, "número de la última versión"),
    ],
)
def test_fallos_con_mensaje_claro(tmp_path, monkeypatch, github, responder, texto):
    github.responder = responder
    with client(tmp_path, monkeypatch) as api:
        response = buscar(api)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "update_unavailable"
    assert texto in response.json()["error"]["message"]


def test_plazo_total(tmp_path, monkeypatch, github):
    monkeypatch.setattr(actualizar, "PLAZO", 0.05)
    monkeypatch.setattr(actualizar, "abrir", lambda *_: time.sleep(0.5))
    with client(tmp_path, monkeypatch) as api:
        assert "tarda demasiado" in buscar(api).json()["error"]["message"]


def test_origin_cuerpo_y_modo(tmp_path, monkeypatch, github):
    with client(tmp_path, monkeypatch) as api:
        assert buscar(api, headers={}).status_code == 403
        assert buscar(api, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 403
        assert buscar(api, headers={"Origin": "https://malo.example"}).status_code == 403
        assert buscar(api, body={"url": "https://malo.example"}).status_code == 422
        assert api.get("/api/desktop").json()["instance"]
    with client(tmp_path / "otro", monkeypatch, desktop=False) as api:
        assert buscar(api).status_code == 404
    assert github.peticiones == []

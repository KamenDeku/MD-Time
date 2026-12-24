"""Modo escritorio: ``python -m app`` de verdad, con un selector falso, y la API del contrato."""

from __future__ import annotations

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import desktop, enuso
from app.main import create_app
from app.version import __version__

BACKEND = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8765"
ORIGIN = {"Origin": BASE}

# Lee la respuesta que prepara la prueba y deja constancia de cómo lo llamaron.
FAKE_CHOOSER = """
import json, sys, time
from pathlib import Path
here = Path(__file__).parent
answer = json.loads((here / "respuesta.json").read_text(encoding="utf-8"))
(here / "llamada.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
time.sleep(answer.get("sleep", 0))
if "raw" in answer:
    Path(sys.argv[3]).write_text(answer["raw"], encoding="utf-8")
else:
    Path(sys.argv[3]).write_text(json.dumps({"path": answer["path"]}), encoding="utf-8")
"""


class Chooser:
    def __init__(self, folder: Path) -> None:
        folder.mkdir()
        self.folder = folder
        script = folder / "selector.py"
        script.write_text(FAKE_CHOOSER, encoding="utf-8")
        if sys.platform == "win32":
            self.command = folder / "selector.cmd"
            self.command.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="mbcs")
        else:
            self.command = folder / "selector.sh"
            self.command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            self.command.chmod(0o755)

    def answers(self, path: object, **extra) -> None:
        data = {"path": None if path is None else str(path), **extra}
        (self.folder / "respuesta.json").write_text(json.dumps(data), encoding="utf-8")

    @property
    def called_with(self) -> list[str]:
        return json.loads((self.folder / "llamada.json").read_text(encoding="utf-8"))


class Folders:
    def __init__(self, tmp: Path) -> None:
        self.data = tmp / "datos"
        self.music = tmp / "musica"
        self.config = tmp / "ajustes" / "config.json"
        self.web = tmp / "web"
        for folder in (self.data, self.music, self.config.parent, self.web):
            folder.mkdir(parents=True)
        (self.web / "index.html").write_text("<!doctype html><title>web propia</title>", encoding="utf-8")
        self.config.write_text('{"version": 1}', encoding="utf-8")
        self.chooser = Chooser(tmp / "selector")

    def env(self) -> dict[str, str]:
        return {
            "MUSICA_ESCRITORIO": "1",
            "MUSICA_DIR": str(self.data),
            "MUSICA_LOCAL": str(self.music),
            "MUSICA_PRIVADO": str(self.config.parent / "privado"),
            "MUSICA_WEB": str(self.web),
            "MUSICA_CONFIG": str(self.config),
            "MUSICA_ELEGIR": str(self.chooser.command),
        }


def make_library(folder: Path, tracks: int) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(folder / "musica.db")
    conn.execute("CREATE TABLE tracks (id TEXT)")
    conn.executemany("INSERT INTO tracks VALUES (?)", [(str(n),) for n in range(tracks)])
    conn.commit()
    conn.close()
    return folder


@pytest.fixture
def folders(tmp_path: Path) -> Folders:
    return Folders(tmp_path)


# -- procesos reales ----------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server:
    def __init__(self, folders: Folders, log: Path, port: int | None = None, **extra: str) -> None:
        self.port = port or _free_port()  # el 8765 puede estar en uso por una app real
        self.log = log
        env = {**os.environ, **folders.env(), "MUSICA_PORT": str(self.port), **extra}
        for name in ("MUSICA_COOKIES", "MUSICA_AVISO", "MUSICA_DIR_ANFITRION", "MUSICA_HOST"):
            if name not in extra:
                env.pop(name, None)
        with log.open("wb") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "app"], cwd=BACKEND, env=env, stdout=out, stderr=subprocess.STDOUT
            )

    @property
    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def request(self, method: str, path: str, body: object = None, origin: str | None = "own"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{self.port}" if origin == "own" else origin
        payload = None
        if body is not None:
            payload = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            kind = response.getheader("content-type", "")
            return response.status, json.loads(raw) if "json" in kind else raw.decode("utf-8", "replace")
        finally:
            conn.close()

    def wait_up(self) -> "Server":
        deadline = time.monotonic() + 40
        while True:
            try:
                if self.request("GET", "/api/health")[0] == 200:
                    return self
            except OSError:
                pass
            assert self.proc.poll() is None, self.output
            assert time.monotonic() < deadline, "la app no arrancó: " + self.output
            time.sleep(0.2)

    def wait_exit(self, timeout: float = 30) -> int:
        return self.proc.wait(timeout=timeout)


@pytest.fixture
def start(folders: Folders, tmp_path: Path):
    servers: list[Server] = []

    def launch(port: int | None = None, **extra: str) -> Server:
        server = Server(folders, tmp_path / f"salida{len(servers)}.log", port, **extra)
        servers.append(server)
        return server

    yield launch
    for server in servers:
        if server.proc.poll() is None:
            server.proc.kill()
            server.proc.wait()


def test_elegir_aplicar_y_salir_con_75_dejando_config_nueva(folders: Folders, start, tmp_path: Path):
    server = start(MUSICA_AVISO="carpetas_revertidas").wait_up()
    status, info = server.request("GET", "/api/desktop")
    instance = info.pop("instance")
    assert (status, info) == (200, {"desktop": True, "version": __version__, "notice": "carpetas_revertidas"})
    assert len(instance) == 32 and instance != desktop.INSTANCE  # uno por proceso
    assert "web propia" in server.request("GET", "/")[1]  # MUSICA_WEB manda

    nueva = tmp_path / "Música nueva" / "MD-Time"
    folders.chooser.answers(nueva)
    status, picked = server.request("POST", "/api/desktop/folders/pick", {"key": "data"})
    assert status == 200, picked
    assert picked["ok"] is True and picked["library"] is False and picked["count"] is None
    assert picked["path"] == str(nueva)
    assert not nueva.exists()  # elegir no crea nada
    assert folders.chooser.called_with[:2] == ["--elegir-carpeta", str(folders.data)]

    status, body = server.request("POST", "/api/desktop/folders/apply", {"proposal": picked["proposal"]})
    assert status == 202, body
    assert server.wait_exit() == 75, server.output
    assert "Application shutdown complete" in server.output
    written = json.loads((folders.config.parent / "config.nueva.json").read_text(encoding="utf-8"))
    assert written == {"version": 1, "data_dir": str(nueva), "music_dir": str(folders.music)}
    assert folders.config.read_text(encoding="utf-8") == '{"version": 1}'  # la sustituye el supervisor
    assert nueva.is_dir() and list(nueva.iterdir()) == []
    assert not (folders.data / enuso.NOMBRE).exists()


def test_salir_termina_con_0_aunque_la_pagina_siga_escuchando(folders: Folders, start):
    server = start().wait_up()
    events = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    events.request("GET", "/api/events")
    assert events.getresponse().status == 200
    marca = json.loads((folders.data / enuso.NOMBRE).read_text(encoding="utf-8"))
    assert marca["tipo"] == "escritorio"

    assert server.request("POST", "/api/desktop/quit", {})[0] == 202
    assert server.wait_exit(15) == 0, server.output
    events.close()
    assert "Application shutdown complete" in server.output
    assert not (folders.data / enuso.NOMBRE).exists()


def test_dos_procesos_con_la_misma_biblioteca_el_segundo_sale_con_4(folders: Folders, start):
    first = start().wait_up()
    second = start()
    assert second.wait_exit(40) == 4, second.output
    assert "MD-Time ya está abierto con esta biblioteca (en la app de Windows)" in second.output
    assert "Traceback" not in second.output
    assert first.proc.poll() is None
    assert first.request("GET", "/api/health")[0] == 200
    assert json.loads((folders.data / enuso.NOMBRE).read_text(encoding="utf-8"))["id"]


def test_si_otro_toma_la_biblioteca_sale_con_4_y_no_toca_su_marca(folders: Folders, start):
    server = start().wait_up()
    ajena = json.dumps({"id": "otro", "tipo": "docker", "latido": 1})
    (folders.data / enuso.NOMBRE).write_text(ajena, encoding="utf-8")
    assert server.wait_exit(30) == 4, server.output
    assert (folders.data / enuso.NOMBRE).read_text(encoding="utf-8") == ajena


def test_puerto_ocupado_es_una_caida_no_una_carpeta_mala(folders: Folders, start):
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        server = start(port=occupied.getsockname()[1])
        assert server.wait_exit() == 1, server.output
    assert not (folders.data / enuso.NOMBRE).exists()


def test_si_la_pagina_se_va_el_selector_no_queda_abierto(folders: Folders, start):
    server = start().wait_up()
    folders.chooser.answers(None, sleep=60)
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    conn.request(
        "POST", "/api/desktop/folders/pick", body=b'{"key": "music"}',
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{server.port}"},
    )
    deadline = time.monotonic() + 20
    while not (folders.chooser.folder / "llamada.json").exists():
        assert time.monotonic() < deadline, server.output
        time.sleep(0.05)
    assert server.request("POST", "/api/desktop/folders/pick", {"key": "data"})[0] == 409  # uno a la vez
    assert server.request("GET", "/api/health")[0] == 200  # la app sigue atendiendo
    conn.close()

    folders.chooser.answers(None)
    deadline = time.monotonic() + 10
    while True:
        status, body = server.request("POST", "/api/desktop/folders/pick", {"key": "data"})
        if status == 200:
            break
        assert time.monotonic() < deadline, body
        time.sleep(0.2)
    assert body == {"cancelled": True}


# -- la API (en el mismo proceso) ---------------------------------------------


class Api:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.ctx = client.app.state.ctx
        self.exits: list[int] = []
        self.ctx.request_exit = self.exits.append

    def post(self, path: str, body: dict, headers: dict | None = ORIGIN):
        return self.client.post(f"/api/desktop/{path}", json=body, headers=headers or {})

    def pick(self, key: str = "data") -> dict:
        response = self.post("folders/pick", {"key": key})
        assert response.status_code == 200, response.text
        return response.json()

    def apply(self, proposal: str):
        return self.post("folders/apply", {"proposal": proposal})


@pytest.fixture
def api(folders: Folders, monkeypatch):
    for name, value in folders.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("MUSICA_AVISO", raising=False)
    app = create_app(dist_dir=folders.web, data_dir=folders.data)
    with TestClient(app, base_url=BASE) as client:
        yield Api(client)


def test_fuera_de_escritorio_solo_responde_la_version(client: TestClient):
    assert client.get("/api/desktop").json() == {"desktop": False, "version": __version__}
    for path, body in (("folders/pick", {"key": "data"}), ("folders/apply", {"proposal": "x"}), ("quit", {})):
        response = client.post(f"/api/desktop/{path}", json=body, headers=ORIGIN)
        assert response.status_code == 404, path


@pytest.mark.parametrize("path, body", [
    ("folders/pick", {"key": "data"}), ("folders/apply", {"proposal": "x"}), ("quit", {}),
])
def test_los_post_exigen_origin_propio(api: Api, path: str, body: dict):
    for headers in (None, {"Origin": "http://malo.example"}, {"Sec-Fetch-Site": "same-origin"}):
        assert api.post(path, body, headers).status_code == 403, headers
    assert api.exits == []


def test_la_api_nunca_acepta_rutas(api: Api, folders: Folders):
    assert api.post("folders/pick", {"key": "data", "path": "/etc"}).status_code == 422
    assert api.post("folders/pick", {"key": "otra"}).status_code == 422
    assert api.post("folders/apply", {"proposal": "x", "path": "/etc"}).status_code == 422
    assert api.post("quit", {"code": 75}).status_code == 422
    assert api.apply("inventada").status_code == 404


def test_cancelar_en_el_selector(api: Api, folders: Folders):
    folders.chooser.answers(None)
    assert api.pick("music") == {"cancelled": True}
    assert folders.chooser.called_with[1] == str(folders.music)


@pytest.mark.parametrize("raw", ["", "no es json", '{"otra": 1}', '{"path": 7}'])
def test_selector_que_responde_mal(api: Api, folders: Folders, raw: str):
    folders.chooser.answers("x", raw=raw)
    response = api.post("folders/pick", {"key": "data"})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "picker_failed"
    folders.chooser.answers(None)
    assert api.pick() == {"cancelled": True}  # no quedó ocupado


def test_selector_que_tarda_demasiado_se_cancela(api: Api, folders: Folders, monkeypatch):
    monkeypatch.setattr(desktop, "PICK_TIMEOUT", 0.5)
    folders.chooser.answers(None, sleep=30)
    started = time.monotonic()
    assert api.pick() == {"cancelled": True}
    assert time.monotonic() - started < 10


def test_carpeta_que_no_vale_da_el_motivo_y_no_se_puede_aplicar(api: Api, folders: Folders):
    for path, motivo in ((folders.music, "carpeta de tu música"), (folders.data, "Ya estás usando")):
        folders.chooser.answers(path)
        picked = api.pick()
        assert picked["ok"] is False and motivo in picked["message"]
        assert api.apply(picked["proposal"]).status_code == 404


def test_biblioteca_existente_dice_cuantas_canciones_sin_tocarla(api: Api, folders: Folders, tmp_path: Path):
    other = make_library(tmp_path / "otra biblioteca", 3)
    (other / enuso.NOMBRE).write_text("{}", encoding="utf-8")
    before = sorted(p.name for p in other.iterdir())
    folders.chooser.answers(other)
    picked = api.pick()
    assert (picked["ok"], picked["library"], picked["count"]) == (True, True, 3)
    assert "puede estar abierta" in " ".join(picked["warnings"])
    assert sorted(p.name for p in other.iterdir()) == before


def test_carpeta_con_otras_cosas_usa_la_subcarpeta(api: Api, folders: Folders, tmp_path: Path):
    other = tmp_path / "Fotos"
    other.mkdir()
    (other / "foto.jpg").write_bytes(b"x")
    folders.chooser.answers(other)
    picked = api.pick()
    assert picked["ok"] is True and picked["path"] == str(other / "MD-Time")
    assert "subcarpeta MD-Time" in picked["warnings"][0]
    assert api.apply(picked["proposal"]).status_code == 202
    assert api.exits == [75]
    assert [p.name for p in other.iterdir() if p.is_file()] == ["foto.jpg"]


def test_cambiar_la_musica_conserva_los_datos_y_la_propuesta_sirve_una_vez(api: Api, folders: Folders, tmp_path: Path):
    other = tmp_path / "otra música"
    other.mkdir()
    folders.chooser.answers(other)
    picked = api.pick("music")
    assert (picked["ok"], picked["library"], picked["path"]) == (True, False, str(other))
    assert api.apply(picked["proposal"]).status_code == 202
    written = json.loads((folders.config.parent / "config.nueva.json").read_text(encoding="utf-8"))
    assert written == {"version": 1, "data_dir": str(folders.data), "music_dir": str(other)}
    # Ya se está reiniciando: nada nuevo empieza.
    assert api.apply(picked["proposal"]).status_code == 503
    assert api.client.post("/api/folders/check", json={}, headers=ORIGIN).status_code == 503
    assert api.exits == [75]


def test_vuelve_a_comprobar_al_aplicar(api: Api, folders: Folders, tmp_path: Path):
    other = tmp_path / "se llena"
    other.mkdir()
    folders.chooser.answers(other)
    picked = api.pick()
    (other / "algo.txt").write_text("x", encoding="utf-8")
    response = api.apply(picked["proposal"])
    assert response.status_code == 409 and response.json()["error"]["code"] == "folders_invalid"
    assert api.apply(picked["proposal"]).status_code == 404  # ya se usó
    assert api.exits == [] and not (folders.config.parent / "config.nueva.json").exists()


def test_la_propuesta_caduca(api: Api, folders: Folders, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(desktop, "PROPOSAL_TTL", 0.0)
    folders.chooser.answers(tmp_path / "nueva")
    assert api.apply(api.pick()["proposal"]).status_code == 404


def test_con_trabajos_activos_no_se_cambia(api: Api, folders: Folders, tmp_path: Path, monkeypatch):
    folders.chooser.answers(tmp_path / "nueva")
    proposal = api.pick()["proposal"]
    monkeypatch.setattr(api.ctx.db, "active_jobs", lambda: [{"id": "j"}])
    response = api.apply(proposal)
    assert response.status_code == 409 and response.json()["error"]["code"] == "jobs_active"
    assert api.exits == []
    monkeypatch.setattr(api.ctx.db, "active_jobs", lambda: [])
    assert api.apply(proposal).status_code == 202  # al terminar, la misma elección vale


def test_comprobar_carpetas_muestra_la_ruta_real(api: Api, folders: Folders, monkeypatch):
    monkeypatch.setenv("MUSICA_DIR_ANFITRION", "C:/no/es/esta")
    checked = api.client.post("/api/folders/check", json={}, headers=ORIGIN).json()
    assert checked["docker"] is False
    assert [f["path"] for f in checked["folders"]] == [str(folders.data), str(folders.music)]


def test_musica_web_manda_sobre_la_carpeta_del_repositorio(folders: Folders, monkeypatch):
    monkeypatch.setenv("MUSICA_WEB", str(folders.web))
    with TestClient(create_app(data_dir=folders.data), base_url=BASE) as client:
        assert "web propia" in client.get("/").text


def test_el_cierre_suelta_la_biblioteca(tmp_path: Path):
    data = tmp_path / "datos"
    app = create_app(data_dir=data)
    with TestClient(app, base_url=BASE):
        assert (data / enuso.NOMBRE).is_file()
    assert not (data / enuso.NOMBRE).exists()
    assert not [t for t in threading.enumerate() if t.name == "musica-en-uso"]

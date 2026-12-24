"""Comprobar carpetas (spec de configuración §5.1, criterio A9). Todo en carpetas temporales."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import folders, local
from app.main import create_app

from conftest import fake_analyzer

ORIGIN = "http://127.0.0.1:8765"
POST = {"Origin": ORIGIN}
POSIX = pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="permisos POSIX, sin root")


def _app(tmp_path: Path, music: Path) -> TestClient:
    app = create_app(dist_dir=None, data_dir=tmp_path / "datos", analyzer=fake_analyzer, local_dir=music)
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def music(tmp_path: Path) -> Path:
    folder = tmp_path / "musica"
    (folder / "Discos").mkdir(parents=True)
    (folder / "uno.mp3").write_bytes(b"x")
    (folder / "Discos" / "dos.flac").write_bytes(b"x")
    (folder / "notas.txt").write_bytes(b"no es musica")
    return folder


@pytest.fixture(autouse=True)
def no_host(monkeypatch):
    monkeypatch.delenv(folders.HOST_DATA_VAR, raising=False)
    monkeypatch.delenv(folders.HOST_MUSIC_VAR, raising=False)


def _check(client: TestClient, **kwargs):
    return client.post("/api/folders/check", json={}, headers=POST, **kwargs)


def _by_key(response) -> dict:
    return {item["key"]: item for item in response.json()["folders"]}


def _snapshot(folder: Path) -> dict:
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*")} | {
        str(folder): folder.stat().st_mtime_ns
    }


def test_todo_bien_cuenta_canciones_y_archivos(tmp_path, music):
    with _app(tmp_path, music) as client:
        response = _check(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["docker"] is False
    found = _by_key(response)
    assert found["music"] | {"path": None} == {
        "key": "music", "path": None, "exists": True, "readable": True, "writable": True,
        "count": 2, "truncated": False,
    }
    assert found["data"]["exists"] and found["data"]["readable"] and found["data"]["writable"]
    assert found["data"]["count"] == 0


def test_docker_usa_las_rutas_del_equipo_como_texto(tmp_path, music, monkeypatch):
    monkeypatch.setenv(folders.HOST_DATA_VAR, "C:/Users/TU-USUARIO/Music/MD-Time")
    monkeypatch.setenv(folders.HOST_MUSIC_VAR, "C:/Users/TU-USUARIO/Music")
    with _app(tmp_path, music) as client:
        body = _check(client).json()
    assert body["docker"] is True
    paths = {item["key"]: item["path"] for item in body["folders"]}
    assert paths == {"data": "C:/Users/TU-USUARIO/Music/MD-Time", "music": "C:/Users/TU-USUARIO/Music"}
    assert str(tmp_path) not in str(body)  # la ruta de dentro del contenedor no sale


def test_docker_sin_la_variable_de_musica_no_inventa_ruta(tmp_path, music, monkeypatch):
    monkeypatch.setenv(folders.HOST_DATA_VAR, "./data")
    with _app(tmp_path, music) as client:
        body = _check(client).json()
    assert {item["key"]: item["path"] for item in body["folders"]} == {"data": "./data", "music": None}


def test_sin_docker_muestra_la_ruta_real(tmp_path, music):
    with _app(tmp_path, music) as client:
        found = _by_key(_check(client))
    assert found["music"]["path"] == str(music)
    assert found["data"]["path"] == str(tmp_path / "datos")


def test_carpeta_de_musica_ausente(tmp_path):
    with _app(tmp_path, tmp_path / "no-existe") as client:
        music = _by_key(_check(client))["music"]
    assert not (tmp_path / "no-existe").exists()  # comprobar no la crea
    assert music["exists"] is False and music["readable"] is False and music["writable"] is False
    assert music["count"] is None


def test_biblioteca_vacia_es_cero_y_no_un_error(tmp_path):
    empty = tmp_path / "vacia"
    empty.mkdir()
    with _app(tmp_path, empty) as client:
        music = _by_key(_check(client))["music"]
    assert music["exists"] and music["readable"] and music["count"] == 0


@POSIX
def test_sin_permiso_se_distingue_de_ausente(tmp_path, music):
    music.chmod(0o000)
    try:
        with _app(tmp_path, music) as client:
            found = _by_key(_check(client))["music"]
    finally:
        music.chmod(0o755)
    assert found["exists"] is True
    assert found["readable"] is False and found["writable"] is False
    assert found["count"] is None


@POSIX
def test_musica_de_solo_lectura_no_se_escribe_y_queda_igual(tmp_path, music):
    before = _snapshot(music)
    music.chmod(0o555)
    try:
        with _app(tmp_path, music) as client:
            found = _by_key(_check(client))["music"]
            _check(client)
    finally:
        music.chmod(0o755)
    assert found["readable"] is True and found["writable"] is False and found["count"] == 2
    assert _snapshot(music) == before  # ni un archivo nuevo ni una fecha cambiada


def test_musica_no_recibe_ninguna_escritura(tmp_path, music, monkeypatch):
    """A9: aunque se pudiera escribir, la comprobación de música solo consulta."""
    before = _snapshot(music)
    real_mkstemp = folders.tempfile.mkstemp
    targets: list[str] = []

    def spy(*args, **kwargs):
        targets.append(str(kwargs.get("dir")))
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(folders.tempfile, "mkstemp", spy)
    with _app(tmp_path, music) as client:
        assert _check(client).status_code == 200
    assert targets == [str(tmp_path / "datos")]
    assert _snapshot(music) == before


def test_datos_el_temporal_se_borra_siempre(tmp_path, music):
    with _app(tmp_path, music) as client:
        data = tmp_path / "datos"
        before = sorted(p.name for p in data.iterdir())
        _check(client)
        assert sorted(p.name for p in data.iterdir()) == before


def test_datos_el_temporal_se_borra_aunque_falle_la_escritura(tmp_path, music, monkeypatch):
    def broken(fd, data):
        raise OSError(28, "disco lleno")

    monkeypatch.setattr(folders.os, "write", broken)
    with _app(tmp_path, music) as client:
        data = tmp_path / "datos"
        before = sorted(p.name for p in data.iterdir())
        found = _by_key(_check(client))["data"]
        assert sorted(p.name for p in data.iterdir()) == before
    assert found["exists"] is True and found["writable"] is False


@POSIX
def test_datos_sin_permiso_de_escritura(tmp_path, music):
    with _app(tmp_path, music) as client:
        data = tmp_path / "datos"
        data.chmod(0o555)
        try:
            found = _by_key(_check(client))["data"]
        finally:
            data.chmod(0o755)
    assert found["readable"] is True and found["writable"] is False


def test_limite_de_archivos(tmp_path, music, monkeypatch):
    monkeypatch.setattr(local, "MAX_FILES", 1)
    with _app(tmp_path, music) as client:
        found = _by_key(_check(client))["music"]
    assert found["count"] == 1 and found["truncated"] is True


def test_no_toca_la_lista_de_archivos_de_la_app(tmp_path, music):
    with _app(tmp_path, music) as client:
        listing = client.get("/api/local").json()["files"]
        (music / "tres.mp3").write_bytes(b"x")
        _check(client)
        assert [f["id"] for f in client.get("/api/local").json()["files"]] != []
        assert len(listing) == 2


def test_la_peticion_no_acepta_rutas(tmp_path, music):
    with _app(tmp_path, music) as client:
        for body in ({"path": "/etc"}, {"data": "/tmp"}, {"folder": "C:/"}):
            response = client.post("/api/folders/check", json=body, headers=POST)
            assert response.status_code == 422, body


@pytest.mark.parametrize("headers", [
    {},
    {"Origin": "http://evil.example"},
    {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    {"Origin": ORIGIN, "Sec-Fetch-Site": "same-site"},
])
def test_otra_web_no_puede_pedirlo(tmp_path, music, headers):
    with _app(tmp_path, music) as client:
        response = client.post("/api/folders/check", json={}, headers=headers)
    if headers == {}:
        assert response.status_code == 200  # igual que el resto de POST sin Origin (curl local)
    else:
        assert response.status_code == 403
        assert "x-content-type-options" in response.headers


def test_tipo_distinto_de_json(tmp_path, music):
    with _app(tmp_path, music) as client:
        response = client.post(
            "/api/folders/check", content=b"{}", headers={**POST, "Content-Type": "text/plain"}
        )
    assert response.status_code == 415


def test_get_no_existe_y_las_respuestas_son_no_store(tmp_path, music):
    with _app(tmp_path, music) as client:
        assert client.get("/api/folders/check").status_code in {404, 405}
        assert client.post("/api/folders/check", json={}, headers={"Origin": "http://evil.example"}
                           ).headers["cache-control"] == "no-store"


def test_con_una_comprobacion_en_marcha_las_demas_no_esperan(tmp_path, music, monkeypatch):
    release = threading.Event()
    started = threading.Event()
    real = folders._music_folder
    calls = 0

    def slow(root):
        nonlocal calls
        calls += 1
        started.set()
        release.wait(10)
        return real(root)

    monkeypatch.setattr(folders, "_music_folder", slow)
    with _app(tmp_path, music) as client:
        first: list[int] = []
        holder = threading.Thread(target=lambda: first.append(_check(client).status_code))
        holder.start()
        try:
            assert started.wait(5)
            began = time.monotonic()
            results: list = []
            guard = threading.Lock()

            def go():
                response = _check(client)
                with guard:
                    results.append(response)

            threads = [threading.Thread(target=go) for _ in range(60)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(8)
            assert len(results) == 60
            assert time.monotonic() - began < 6
            assert {r.status_code for r in results} == {409}
            assert {r.json()["error"]["code"] for r in results} == {"folders_busy"}
            assert results[0].json()["error"]["message"] == (
                "Ya se están comprobando tus carpetas. Espera un momento y vuelve a intentarlo."
            )
            assert client.get("/api/health").status_code == 200
            assert calls == 1
        finally:
            release.set()
            holder.join()
        assert first == [200]
        assert _check(client).status_code == 200  # soltada: la siguiente funciona


def test_el_candado_se_suelta_tras_una_excepcion(tmp_path, music, monkeypatch):
    real = folders._music_folder

    def boom(root):
        raise RuntimeError("fallo")

    with _app(tmp_path, music) as client:
        monkeypatch.setattr(folders, "_music_folder", boom)
        assert _check(client).status_code == 500
        assert not folders._LOCK.locked()
        monkeypatch.setattr(folders, "_music_folder", real)
        assert _check(client).status_code == 200


def test_un_recorrido_largo_no_bloquea_el_resto_de_la_app(tmp_path, music, monkeypatch):
    release = threading.Event()
    started = threading.Event()
    real = folders._music_folder

    def slow(root):
        started.set()
        release.wait(5)
        return real(root)

    monkeypatch.setattr(folders, "_music_folder", slow)
    with _app(tmp_path, music) as client:
        thread = threading.Thread(target=lambda: _check(client))
        thread.start()
        try:
            assert started.wait(5)
            began = time.monotonic()
            assert client.get("/api/health").status_code == 200
            assert time.monotonic() - began < 2
        finally:
            release.set()
            thread.join()

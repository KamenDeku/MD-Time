"""API de la fase 2: analyze, descargas, trabajos, eventos, biblioteca y §7."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.safety import ApiError
from app.downloads import map_ytdlp_error
from yt_dlp.utils import DownloadError, UnsupportedError

from conftest import TINY_JPEG, wait_job

VIDEO = "https://www.youtube.com/watch?v=vid1"


def _download(client: TestClient, items, mode: str = "audio") -> str:
    response = client.post("/api/downloads", json={"mode": mode, "items": items})
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


# -- salud y §7 -------------------------------------------------------------

def test_health_tiene_runtime_de_javascript_e_ejs():
    client = TestClient(create_app(dist_dir=None), base_url="http://localhost:8765")
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert set(body) == {"status", "yt_dlp", "ffmpeg", "node", "js_runtime", "ejs"}
    assert body["js_runtime"] is None or body["js_runtime"].startswith("node ")


def test_post_sin_application_json_da_415(client):
    response = client.post(
        "/api/analyze",
        content=json.dumps({"url": VIDEO}),
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "bad_content_type"


def test_origin_ajeno_da_403(client):
    response = client.post(
        "/api/analyze",
        json={"url": VIDEO},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "bad_origin"


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_get_api_desde_otra_web_da_403(client, site):
    response = client.get("/api/health", headers={"Sec-Fetch-Site": site})
    assert response.status_code == 403


@pytest.mark.parametrize("site", [None, "same-origin", "none"])
def test_get_api_sin_contexto_ajeno_sigue_pasando(client, site):
    headers = {} if site is None else {"Sec-Fetch-Site": site}
    assert client.get("/api/health", headers=headers).status_code == 200


def test_todas_las_respuestas_tienen_cabeceras_de_recursos(client):
    for response in (client.get("/api/health"), client.get("/api/no-existe")):
        assert response.headers["cross-origin-resource-policy"] == "same-origin"
        assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("site,status", [("same-origin", 200), ("cross-site", 403), ("same-site", 403)])
def test_origin_null_solo_pasa_si_es_la_misma_app(client, site, status):
    response = client.post(
        "/api/analyze",
        json={"url": VIDEO},
        headers={"Origin": "null", "Sec-Fetch-Site": site},
    )
    assert response.status_code == status


def test_origin_permitido_pasa(client):
    response = client.post(
        "/api/analyze",
        json={"url": VIDEO},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200


def test_cuerpo_invalido_da_422_invalid_request(client):
    response = client.post("/api/analyze", json={"otro": 1})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert isinstance(error["details"], list)


def test_url_invalida_da_422_invalid_url(client):
    response = client.post("/api/analyze", json={"url": "file:///etc/passwd"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_url"


def test_cuerpo_mayor_a_1_mb_se_rechaza(client):
    payload = {"url": VIDEO, "relleno": "x" * (1024 * 1024)}
    response = client.post("/api/analyze", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_demasiados_elementos_se_rechaza(client):
    items = [{"url": VIDEO} for _ in range(501)]
    response = client.post("/api/downloads", json={"mode": "audio", "items": items})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_modo_invalido_se_rechaza(client):
    response = client.post("/api/downloads", json={"mode": "otro", "items": [{"url": VIDEO}]})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_host_ajeno_sigue_dando_400(client):
    response = client.get("/api/health", headers={"host": "evil.example"})
    assert response.status_code == 400


# -- analizar ---------------------------------------------------------------

def test_analyze_video(client):
    body = client.post("/api/analyze", json={"url": VIDEO}).json()
    assert body["kind"] == "video"
    assert body["title"] == "Canción"
    assert body["existing"] == {"video": None, "audio": None}
    assert "heights" not in body


def test_analyze_playlist(client):
    body = client.post(
        "/api/analyze", json={"url": "https://www.youtube.com/playlist?list=x", "playlist": True}
    ).json()
    assert body["kind"] == "playlist"
    assert body["count"] == 2
    assert body["entries"][1]["available"] is False


def test_analyze_url_no_soportada(client):
    response = client.post("/api/analyze", json={"url": "https://example.com/unsupported"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_url"


def test_errores_de_yt_dlp_se_traducen():
    from yt_dlp.utils import ExtractorError

    assert map_ytdlp_error(UnsupportedError("Unsupported URL")).code == "unsupported_url"
    assert map_ytdlp_error(DownloadError("Video unavailable")).status_code == 502
    assert map_ytdlp_error(DownloadError("This video is DRM protected")).code == "unsupported_url"
    assert map_ytdlp_error(ExtractorError("DRM protected")).code == "unsupported_url"


# -- descargas y trabajos ---------------------------------------------------

def test_descarga_crea_pista_y_trabajo_done(client):
    job_id = _download(client, [{"url": VIDEO, "title": "Uno"}])
    job = wait_job(client, job_id)
    assert job["status"] == "done", job["items"]
    assert job["total"] == 1 and job["done"] == 1 and job["failed"] == 0
    item = job["items"][0]
    assert item["status"] == "done"
    assert item["track_id"]

    track = client.get(f"/api/tracks/{item['track_id']}").json()
    assert track["title"] == "Uno"
    assert track["kind"] == "audio"
    assert track["container"] == "wav"

    listing = client.get("/api/jobs").json()
    assert listing[0]["id"] == job_id


def test_item_fallido_no_detiene_al_siguiente(client):
    job_id = _download(
        client,
        [{"url": "https://example.com/fail", "title": "Mala"}, {"url": VIDEO, "title": "Buena"}],
    )
    job = wait_job(client, job_id)
    assert job["status"] == "done"
    assert [item["status"] for item in job["items"]] == ["failed", "done"]
    failed = job["items"][0]
    assert failed["error"] == "El video ya no está disponible."
    assert failed["error_kind"] == "unavailable"
    assert failed["error_detail"] == "Video unavailable"


def test_todos_fallidos_deja_el_trabajo_failed(client):
    job_id = _download(client, [{"url": "https://example.com/fail"}])
    assert wait_job(client, job_id)["status"] == "failed"


def test_duplicado_queda_skipped(client):
    first = wait_job(client, _download(client, [{"url": "https://example.com/dup"}]))
    track_id = first["items"][0]["track_id"]
    second = wait_job(client, _download(client, [{"url": "https://example.com/dup"}]))
    assert second["items"][0]["status"] == "skipped"
    assert second["items"][0]["track_id"] == track_id
    assert len(client.get("/api/tracks").json()) == 1


def test_cancelar_trabajo_en_curso(client):
    job_id = _download(client, [{"url": "https://example.com/slow"}])
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if client.get(f"/api/jobs/{job_id}").json()["status"] == "running":
            break
        time.sleep(0.01)
    response = client.post(f"/api/jobs/{job_id}/cancel", json={})
    assert response.status_code == 202
    assert response.json() == {"status": "cancelling"}
    job = wait_job(client, job_id)
    assert job["status"] == "cancelled"
    assert job["items"][0]["status"] == "cancelled"
    again = client.post(f"/api/jobs/{job_id}/cancel", json={})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "conflict"


def test_trabajo_inexistente_404(client):
    assert client.get("/api/jobs/no-existe").status_code == 404
    assert client.post("/api/jobs/no-existe/cancel", json={}).status_code == 404


# -- biblioteca -------------------------------------------------------------

def _create_track(client: TestClient, url: str = VIDEO) -> str:
    job = wait_job(client, _download(client, [{"url": url, "title": "Uno"}]))
    return job["items"][0]["track_id"]


def test_listar_y_buscar_pistas(client):
    _create_track(client)
    assert len(client.get("/api/tracks").json()) == 1
    assert len(client.get("/api/tracks?q=Uno").json()) == 1
    assert client.get("/api/tracks?q=no-existe").json() == []
    assert client.get("/api/tracks?kind=video").json() == []
    assert client.get("/api/tracks?kind=otro").status_code == 422


def test_patch_metadatos(client):
    track_id = _create_track(client)
    response = client.patch(
        f"/api/tracks/{track_id}", json={"title": "Nuevo", "artist": "X", "album": "Y"}
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["title"], body["artist"], body["album"]) == ("Nuevo", "X", "Y")
    assert client.patch(
        f"/api/tracks/{track_id}", json={"title": "x" * 301}
    ).json()["error"]["code"] == "invalid_request"


def test_media_soporta_range(client):
    track_id = _create_track(client)
    response = client.get(f"/api/tracks/{track_id}/media", headers={"Range": "bytes=0-9"})
    assert response.status_code == 206
    assert response.headers["content-range"].startswith("bytes 0-9/")
    assert len(response.content) == 10
    assert response.headers["content-type"] == "audio/wav"


def test_cover_y_borrado(client):
    track_id = _create_track(client, "https://example.com/cover")
    cover = client.get(f"/api/tracks/{track_id}/cover")
    assert cover.status_code == 200
    assert cover.headers["content-type"] == "image/jpeg"
    assert cover.content == TINY_JPEG

    data_dir = Path(client.app.state.ctx.data_dir)
    assert (data_dir / "biblioteca" / track_id).is_dir()
    assert client.delete(f"/api/tracks/{track_id}").status_code == 204
    assert not (data_dir / "biblioteca" / track_id).exists()
    assert client.get(f"/api/tracks/{track_id}").status_code == 404
    assert client.get(f"/api/tracks/{track_id}/media").status_code == 404


def test_pista_inexistente_404(client):
    assert client.get(f"/api/tracks/{'0' * 32}").status_code == 404
    assert client.get("/api/tracks/../../etc/passwd").status_code in (404, 422)


# -- eventos SSE ------------------------------------------------------------

def test_events_entrega_el_estado_inicial(client):
    job_id = _download(client, [{"url": "https://example.com/slow"}])
    try:
        with client.stream("GET", "/api/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            lines = []
            deadline = time.monotonic() + 5
            for line in response.iter_lines():
                lines.append(line)
                if any(job_id in text for text in lines):
                    break
                assert time.monotonic() < deadline
        text = "\n".join(lines)
        assert "event: job" in text
        assert job_id in text
    finally:
        client.post(f"/api/jobs/{job_id}/cancel", json={})


def test_un_500_no_manejado_conserva_cabeceras_y_no_filtra_detalles(client, caplog):
    from starlette.routing import Route

    async def boom(request):
        raise RuntimeError("secreto-interno")

    client.app.router.routes.insert(0, Route("/api/_boom", boom))

    with caplog.at_level("ERROR"):
        response = client.get("/api/_boom")
    assert response.status_code == 500
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "secreto-interno" not in response.text
    assert response.json()["error"]["code"] == "internal_error"
    assert "secreto-interno" in caplog.text  # el error sigue en los registros


# -- sugerencias de nombre con IA (10.2) ---------------------------------------------------------------------

import threading as _threading

from app import ai_names as _ai
from app import naming as _naming

_ORIGIN = {"Origin": "http://127.0.0.1:8765"}


class FakeProvider:
    """Proveedor falso: nunca lanza ningún proceso. ``gate`` bloquea la primera tanda hasta soltarla."""

    def __init__(self, provider_id="claude", installed=True, gate=None, calls=None):
        self.id, self.label = provider_id, provider_id.title()
        self._installed, self.gate, self.calls = installed, gate, calls if calls is not None else []
        self.started = _threading.Event()

    def available(self):
        return _ai.Availability(self._installed, "1.0" if self._installed else "", "" if self._installed else "no encontrado")

    def suggest(self, items, style, deadline):
        self.calls.append((list(items), style))
        self.started.set()
        if self.gate is not None:
            self.gate.wait(10)
        out = []
        for item in items:
            if item.title.startswith("MALO"):
                out.append(_ai.AiResult(item.key, None, "invalid"))
            else:
                out.append(_ai.AiResult(item.key, f"{item.title} - IA", None))
        return out


@pytest.fixture
def ai(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICA_PRIVADO", str(tmp_path / "privado-ia"))
    state = {"provider": FakeProvider()}
    client.app.state.ctx._ai_factory = lambda cfg: state["provider"] if cfg["provider"] == "claude" else FakeProvider(cfg["provider"])
    client.headers.update(_ORIGIN)
    return client, state


def _enable(client, **extra):
    response = client.put("/api/ai", json={"enabled": True, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def _wait_ai(client, status="done"):
    for _ in range(300):
        body = client.get("/api/names/ai").json()
        if body["status"] == status:
            return body
        time.sleep(0.02)
    raise AssertionError(body)


def test_ai_apagada_por_omision_y_409(ai, monkeypatch):
    client, state = ai
    monkeypatch.setattr(_ai, "_is_windows", lambda: False)  # sin campos de WSL fuera de Windows
    body = client.get("/api/ai").json()
    assert body["enabled"] is False and body["warning"] is None and "wsl_distros" not in body
    assert [p["id"] for p in body["providers"]] == ["claude", "copilot"]
    track = _create_track(client)
    response = client.post("/api/names/ai", json={"tracks": [track]})
    assert response.status_code == 409 and response.json()["error"]["code"] == "ai_disabled"
    assert state["provider"].calls == []


def test_put_ai_guarda_valida_y_persiste(ai):
    client, _ = ai
    body = _enable(client, provider="copilot", model="gpt-5:x", style_examples=False)
    assert (body["enabled"], body["provider"], body["model"], body["style_examples"]) == (True, "copilot", "gpt-5:x", False)
    assert client.get("/api/ai").json()["provider"] == "copilot"
    for bad in ({"provider": "otro"}, {"model": "a b"}, {"enabled": "si"}, {"extra": 1}, {"runner": "x"}, {"wsl_distro": "../a"}):
        assert client.put("/api/ai", json=bad).status_code in (400, 422), bad
    assert client.get("/api/ai").json()["provider"] == "copilot"


def test_ai_check_comprueba_y_get_usa_la_memoria(ai):
    client, state = ai
    assert {p["installed"] for p in client.get("/api/ai").json()["providers"]} == {None}
    body = client.post("/api/ai/check", json={}).json()
    assert [p["installed"] for p in body["providers"]] == [True, True] and body["providers"][0]["version"] == "1.0"
    state["provider"] = FakeProvider(installed=False)
    assert client.get("/api/ai").json()["providers"][0]["installed"] is True  # GET no vuelve a comprobar
    assert client.post("/api/ai/check", json={}).json()["providers"][0]["reason"] == "no encontrado"


def test_proveedor_no_instalado_error_claro_sin_lanzar_nada(ai):
    client, state = ai
    state["provider"] = FakeProvider(installed=False)
    _enable(client)
    track = _create_track(client)
    response = client.post("/api/names/ai", json={"tracks": [track]})
    assert response.status_code == 409 and response.json()["error"]["code"] == "ai_unavailable"
    assert "no encontrado" in response.json()["error"]["message"]
    assert state["provider"].calls == [] and client.get("/api/names/ai").json()["status"] == "idle"


def test_tanda_con_filas_buenas_y_malas(ai):
    client, state = ai
    _enable(client)
    good = _create_track(client)
    bad_job = wait_job(client, _download(client, [{"url": "https://www.youtube.com/watch?v=v2", "title": "MALO uno"}]))
    bad = bad_job["items"][0]["track_id"]
    response = client.post("/api/names/ai", json={"tracks": [good, bad]})
    assert response.status_code == 202
    done = _wait_ai(client)
    by_id = {r["id"]: r for r in done["results"]}
    assert by_id[good]["ai_name"] == "Uno - IA" and by_id[good]["ai_error"] is None and by_id[good]["provider"] == "claude"
    assert by_id[bad]["ai_name"] is None and by_id[bad]["ai_error"] == "invalid"
    assert (done["done"], done["total"], done["ok"], done["progress"]) == (2, 2, 1, 1.0)
    # lo que ve la IA: claves locales, sin ids reales, con la plantilla y sin descripción
    items, style = state["provider"].calls[0]
    blob = json.dumps([i.__dict__ for i in items])
    assert good not in blob and bad not in blob and [i.key for i in items] == ["1", "2"]
    assert style.template == _naming.Rules().formato


def test_tracks_inexistente_404_y_cuerpo_invalido(ai):
    client, _ = ai
    _enable(client)
    assert client.post("/api/names/ai", json={"tracks": ["no-existe"]}).status_code == 404
    assert client.post("/api/names/ai", json={}).status_code == 422
    assert client.post("/api/names/ai", json={"tracks": ["a"], "files": ["b"]}).status_code == 422
    assert client.post("/api/names/ai", json={"tracks": [str(i) for i in range(41)]}).status_code == 422
    assert client.post("/api/names/ai", json={"tracks": ["a"], "x": 1}).status_code == 422


def test_archivos_de_nombres(ai, local_dir):
    client, state = ai
    _enable(client)
    (local_dir / "Canción rara.mp3").write_bytes(b"x")
    files = client.post("/api/names/analyze", json={}).json()["files"]
    assert client.post("/api/names/ai", json={"files": ["no-existe"]}).status_code == 409
    response = client.post("/api/names/ai", json={"files": [files[0]["id"]]})
    assert response.status_code == 202
    done = _wait_ai(client)
    assert done["results"][0]["id"] == files[0]["id"] and done["results"][0]["ai_name"] == "Canción rara - IA"
    items, _ = state["provider"].calls[0]
    assert str(local_dir) not in json.dumps([i.__dict__ for i in items]) and files[0]["id"] not in json.dumps([i.__dict__ for i in items])


def test_cancelar_a_mitad_y_segunda_operacion_409(ai):
    client, state = ai
    gate = _threading.Event()
    state["provider"] = FakeProvider(gate=gate)
    _enable(client)
    ids = [wait_job(client, _download(client, [{"url": f"https://www.youtube.com/watch?v=c{i}", "title": f"T{i}"}]))["items"][0]["track_id"] for i in range(12)]
    assert client.post("/api/names/ai", json={"tracks": ids}).status_code == 202
    assert state["provider"].started.wait(5)
    second = client.post("/api/names/ai", json={"tracks": ids[:1]})
    assert second.status_code == 409 and second.json()["error"]["code"] == "conflict"
    assert client.post("/api/names/ai/cancel", json={}).status_code == 202
    gate.set()
    done = _wait_ai(client, "cancelled")
    assert len(done["results"]) == 10 and done["done"] == 10 and len(state["provider"].calls) == 1
    assert client.post("/api/names/ai", json={"tracks": ids[:1]}).status_code == 202  # ya se puede otra


def test_ai_exige_origin_propio(ai):
    client, _ = ai
    track = _create_track(client)
    calls = [("put", "/api/ai", {"enabled": True}), ("post", "/api/ai/check", {}),
             ("post", "/api/names/ai", {"tracks": [track]}), ("post", "/api/names/ai/cancel", {})]
    plain = TestClient(client.app, base_url="http://127.0.0.1:8765")  # sin Origin por omisión
    for method, path, body in calls:
        for headers in ({}, {"Origin": "http://evil.example"}, {"Origin": "null"}):
            response = plain.request(method.upper(), path, json=body, headers=headers)
            assert response.status_code == 403 and response.json()["error"]["code"] == "bad_origin", (path, headers)
        assert plain.request(method.upper(), path, json=body, headers=_ORIGIN).status_code != 403
    assert plain.get("/api/ai").status_code == 200  # leer no exige Origin
    big = plain.put("/api/ai", content=b'{"model": "' + b"a" * 70000 + b'"}', headers={**_ORIGIN, "Content-Type": "application/json"})
    assert big.status_code == 422


def test_get_ai_en_windows_trae_runner_y_distros_sin_llamar_a_wsl(ai, monkeypatch):
    client, _ = ai
    monkeypatch.setattr(_ai, "_is_windows", lambda: False)
    assert {"runner", "wsl_distro", "wsl_distros"}.isdisjoint(client.get("/api/ai").json())
    monkeypatch.setattr(_ai, "_is_windows", lambda: True)
    monkeypatch.setattr(_ai, "_distros_cache", ["Debian"])
    monkeypatch.setattr(_ai, "run_cli", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debe lanzar nada")))
    body = client.get("/api/ai").json()
    assert (body["windows"], body["runner"], body["wsl_distro"], body["wsl_distros"]) == (True, "auto", "", ["Debian"])
    body = _enable(client, runner="wsl", wsl_distro="Debian")
    assert (body["runner"], body["wsl_distro"]) == ("wsl", "Debian")


def test_ai_check_en_windows_refresca_las_distros(ai, monkeypatch):
    client, _ = ai
    monkeypatch.setattr(_ai, "_is_windows", lambda: True)
    monkeypatch.setattr(_ai, "_distros_cache", ["Vieja"])
    refreshed = []
    monkeypatch.setattr(_ai, "list_wsl_distros", lambda refresh=True: refreshed.append(1) or setattr(_ai, "_distros_cache", ["Nueva"]) or ["Nueva"])
    body = client.post("/api/ai/check", json={}).json()
    assert refreshed and body["wsl_distros"] == ["Nueva"]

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

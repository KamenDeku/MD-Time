from fastapi.testclient import TestClient

from app.main import create_app


def test_health_responde_claves_y_status_ok():
    client = TestClient(create_app(dist_dir=None), base_url="http://localhost:8765")
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"status", "yt_dlp", "ffmpeg", "node", "js_runtime", "ejs"}
    assert body["status"] == "ok"
    # yt-dlp es librería instalada: siempre tiene versión.
    assert isinstance(body["yt_dlp"], str) and body["yt_dlp"]
    # ffmpeg, node y ejs pueden faltar: entonces son null, no error.
    for key in ("ffmpeg", "node", "js_runtime", "ejs"):
        assert body[key] is None or (isinstance(body[key], str) and body[key])


def test_health_acepta_127_0_0_1():
    client = TestClient(create_app(dist_dir=None), base_url="http://127.0.0.1:8765")
    assert client.get("/api/health").status_code == 200

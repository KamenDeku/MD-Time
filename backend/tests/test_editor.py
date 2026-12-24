"""Canal en las pistas, avatares, onda y portada (fase 5)."""

from __future__ import annotations

import sqlite3
import threading
import time

from fastapi.testclient import TestClient

from app.channels import AvatarCache
from app.db import Database, SCHEMA, SCHEMA_VERSION
from app.main import create_app

from conftest import make_audio, requires_ffmpeg, run_ffmpeg, wait_job

ORIGIN = {"Origin": "http://127.0.0.1:8765"}
CHANNEL = "https://www.youtube.com/channel/UC1"
AVATAR = "https://yt3.googleusercontent.com/foto=s88"


def _track(client: TestClient) -> str:
    response = client.post(
        "/api/downloads",
        json={"mode": "audio", "items": [{"url": "https://www.youtube.com/watch?v=a", "title": "A"}]},
    )
    job = wait_job(client, response.json()["job_id"])
    return job["items"][0]["track_id"]


def _cover(client: TestClient, track_id: str, data: bytes, mime: str = "image/png", headers=ORIGIN):
    return client.put(
        f"/api/tracks/{track_id}/cover", content=data, headers={"content-type": mime, **headers}
    )


def test_migracion_de_la_version_1_conserva_los_datos(tmp_path):
    path = tmp_path / "musica.db"
    old = SCHEMA.replace("  channel      TEXT,\n  channel_url  TEXT,\n  channel_avatar TEXT,\n", "")
    old = old.replace(",\n  dismissed   INTEGER NOT NULL DEFAULT 0", "")
    old = old.replace(",\n  error_kind  TEXT NOT NULL DEFAULT 'other',\n  error_detail TEXT", "")
    old = old.replace(",\n  retry_of    TEXT,\n  hidden      INTEGER NOT NULL DEFAULT 0", "")
    assert old != SCHEMA
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " duration, title, created_at) VALUES ('x','u','e','s','audio','original.mp3','mp3',1,'Vieja','t')"
    )
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()
    for _ in range(2):  # abrir dos veces no rompe nada
        db = Database(path)
        [track] = db.list_tracks()
        assert track["title"] == "Vieja" and track["channel"] is None
        assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        items = {row["name"] for row in db.conn.execute("PRAGMA table_info(job_items)")}
        assert {"dismissed", "error_kind", "error_detail"} <= items
        assert db.get_track("x")["description"] is None
        db.close()


def test_avatar_se_guarda_en_las_pistas_del_canal(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        return AVATAR

    app = create_app(data_dir=tmp_path, avatar_fetcher=fetch)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        db = app.state.ctx.db
        db.create_track(
            {"id": "a" * 32, "source_url": "u", "extractor": "e", "source_id": "s",
             "kind": "audio", "file_name": "original.mp3", "container": "mp3", "duration": 1.0,
             "title": "T", "has_cover": 0, "created_at": "t", "channel": "Canal",
             "channel_url": CHANNEL}
        )
        for _ in range(2):
            response = client.post("/api/channels/avatar", json={"url": CHANNEL})
            assert response.json() == {"avatar": AVATAR}
        [track] = client.get("/api/tracks").json()
        assert (track["channel"], track["channel_avatar"]) == ("Canal", AVATAR)
    assert calls == [CHANNEL]


def test_avatar_valida_url_y_origin(client):
    for url in ("http://127.0.0.1/x", "file:///etc/passwd"):
        response = client.post("/api/channels/avatar", json={"url": url})
        assert response.json()["error"]["code"] == "invalid_url"
    response = client.post(
        "/api/channels/avatar", json={"url": CHANNEL}, headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403


def test_cache_de_avatares_limita_la_concurrencia_y_recuerda_fallos():
    active, peak, calls = [], [], []
    lock = threading.Lock()

    def fetch(url):
        with lock:
            active.append(url)
            peak.append(len(active))
            calls.append(url)
        time.sleep(0.03)
        with lock:
            active.remove(url)
        return None if url.endswith("mal") else AVATAR

    cache = AvatarCache(fetch, lambda *_: None, limit=2)
    urls = [f"u{n}" for n in range(6)] * 2 + ["mal"]
    workers = [threading.Thread(target=cache.get, args=(url,)) for url in urls]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert max(peak) <= 2 and len(calls) == 7
    assert cache.get("mal") is None and len(calls) == 7


@requires_ffmpeg
def test_onda_se_calcula_y_se_guarda(client, tmp_path):
    track_id = _track(client)
    folder = client.app.state.ctx.data_dir / "biblioteca" / track_id
    make_audio(folder / "fuerte.mp3", seconds=2.0)
    (folder / "fuerte.mp3").replace(folder / "original.wav")
    client.app.state.ctx.db.conn.execute("UPDATE tracks SET duration = 2.0")
    body = client.get(f"/api/tracks/{track_id}/peaks").json()
    assert body["duration"] == 2.0
    assert 1900 <= len(body["peaks"]) <= 2100
    assert 0.05 < max(body["peaks"]) <= 1
    assert (folder / "peaks.json").is_file()
    (folder / "original.wav").write_bytes(b"roto")
    assert client.get(f"/api/tracks/{track_id}/peaks").json() == body


@requires_ffmpeg
def test_subir_y_quitar_portada(client, tmp_path):
    track_id = _track(client)
    png = tmp_path / "grande.png"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=2000x1500", "-frames:v", "1", str(png))
    response = _cover(client, track_id, png.read_bytes())
    assert response.status_code == 200, response.text
    assert response.json()["has_cover"] and response.json()["has_user_cover"]
    cover = client.get(f"/api/tracks/{track_id}/cover")
    assert cover.content.startswith(b"\xff\xd8\xff")
    body = client.request("DELETE", f"/api/tracks/{track_id}/cover", headers=ORIGIN).json()
    assert not body["has_cover"] and not body["has_user_cover"]
    assert client.get(f"/api/tracks/{track_id}/cover").status_code == 404
    assert list((client.app.state.ctx.data_dir / "tmp").glob("cover-*")) == []


def test_portada_rechaza_lo_que_no_es_imagen_o_llega_sin_origin(client):
    track_id = _track(client)
    assert _cover(client, track_id, b"GIF89a....").status_code == 422
    assert _cover(client, track_id, b"x", headers={}).status_code == 403
    assert _cover(client, track_id, b"x", mime="text/plain").status_code == 415
    big = _cover(client, track_id, b"\xff\xd8\xff" + bytes(5 * 1024 * 1024))
    assert big.status_code == 422
    assert _cover(client, "f" * 32, b"\xff\xd8\xff").status_code == 404

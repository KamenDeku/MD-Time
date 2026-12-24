"""POST /api/exports (§4 y §6) con archivos sintéticos."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import media
from app.db import utc_now

from conftest import make_video, requires_ffmpeg, run_ffmpeg, wait_job

pytestmark = requires_ffmpeg


def _add_track(client: TestClient, kind: str, source: Path, duration: float, **fields) -> str:
    ctx = client.app.state.ctx
    track_id = uuid.uuid4().hex
    folder = ctx.data_dir / "biblioteca" / track_id
    folder.mkdir(parents=True)
    name = f"original{source.suffix}"
    (folder / name).write_bytes(source.read_bytes())
    ctx.db.create_track({
        "id": track_id, "source_url": "https://example.com/x", "extractor": "x",
        "source_id": track_id, "kind": kind, "file_name": name,
        "container": source.suffix[1:], "duration": duration, "title": "Uno",
        "artist": "Canal", "album": None, "has_cover": 0, "created_at": utc_now(), **fields,
    })
    return track_id


def _audio(client: TestClient, tmp_path: Path, seconds: float = 3.0, **fields) -> str:
    source = tmp_path / "a.m4a"
    run_ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
               "-c:a", "aac", "-y", str(source))
    return _add_track(client, "audio", source, seconds, **fields)


def _export(client: TestClient, tracks: list, formats: list, **extra):
    return client.post("/api/exports", json={"tracks": tracks, "formats": formats, **extra})


def _run(client: TestClient, tracks: list, formats: list, **extra) -> dict:
    response = _export(client, tracks, formats, **extra)
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"], timeout=60)


def _exported(client: TestClient) -> Path:
    """Lo exportado ahora va a la carpeta de música."""
    return client.app.state.ctx.local.root


def _tags(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags",
         "-of", "default=noprint_wrappers=1", str(path)],
        check=True, capture_output=True, encoding="utf-8",
    ).stdout
    pairs = (line.removeprefix("TAG:").split("=", 1) for line in out.splitlines() if "=" in line)
    return {key.lower(): value for key, value in pairs}


def test_exporta_formatos_con_recorte_volumen_portada_y_nombres(client, tmp_path, monkeypatch):
    track_id = _audio(client, tmp_path)
    cover = client.app.state.ctx.data_dir / "biblioteca" / track_id / "cover.jpg"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", str(cover))
    calls = []
    real = media.measure_loudness
    monkeypatch.setattr(media, "measure_loudness", lambda *a, **kw: calls.append(1) or real(*a, **kw))

    entry = {"track_id": track_id, "trim": {"start": 0.5, "end": 2.5},
             "metadata": {"title": "Dos: la <vuelta>"}}
    job = _run(client, [entry], ["mp3", "flac", "opus"], loudness={"enabled": True})

    assert job["type"] == "export" and job["status"] == "done", job["items"]
    names = [item["output_name"] for item in job["items"]]
    assert names == [f"Canal - Dos la vuelta.{fmt}" for fmt in ("mp3", "flac", "opus")], " | ".join(str(item["error"]) for item in job["items"])
    assert [item["format"] for item in job["items"]] == ["mp3", "flac", "opus"]
    for name in names:
        info = media.probe(_exported(client) / name)
        assert info.duration == pytest.approx(2.0, abs=0.15)
    assert len(calls) == 1  # una sola medición para los tres formatos
    assert not list((client.app.state.ctx.data_dir / "tmp").iterdir())


def test_canal_en_los_metadatos_exportados(client, tmp_path):
    track_id = _audio(
        client, tmp_path, channel="Canal X",
        channel_url="https://www.youtube.com/@canalx",
    )
    formats = ["mp3", "m4a", "flac", "ogg", "opus", "wav"]
    job = _run(client, [{"track_id": track_id, "metadata": {"artist": "Yo"}}], formats)

    assert job["status"] == "done", job["items"]
    for item in job["items"]:
        found = _tags(_exported(client) / item["output_name"])
        assert found["artist"] == "Yo", "el artista del usuario no se pisa"
        assert found["comment"] == "Canal: Canal X - https://www.youtube.com/@canalx"
        if item["format"] == "wav":  # el INFO de wav no tiene album artist
            assert "album_artist" not in found
        else:
            assert found["album_artist"] == "Canal X"


def test_canal_rellena_el_artista_vacio(client, tmp_path):
    track_id = _audio(client, tmp_path, artist=None, channel="Canal X")
    job = _run(client, [{"track_id": track_id}], ["mp3"])

    assert job["status"] == "done", job["items"]
    found = _tags(_exported(client) / job["items"][0]["output_name"])
    assert found["artist"] == "Canal X"
    assert found["album_artist"] == "Canal X"
    assert found["comment"] == "Canal: Canal X"


def test_no_pisa_archivos_y_sanea_el_nombre(client, tmp_path):
    track_id = _audio(client, tmp_path)
    entry = {"track_id": track_id, "file_name": "../../CON"}
    first = _run(client, [entry, entry], ["m4a"])
    assert [item["output_name"] for item in first["items"]] == ["_CON.m4a", "_CON (2).m4a"]
    assert all((_exported(client) / item["output_name"]).is_file() for item in first["items"])


def test_video_no_supera_720p(client, tmp_path):
    source = tmp_path / "v.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=5:duration=1",
               "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-preset", "ultrafast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", str(source))
    track_id = _add_track(client, "video", source, 1.0)
    job = _run(client, [{"track_id": track_id}], ["mp4"])
    assert job["status"] == "done", job["items"]
    info = media.probe(_exported(client) / job["items"][0]["output_name"])
    assert (info.width, info.height) == (1280, 720)


def test_genre_en_formatos_y_original_intacto(client, tmp_path):
    source = make_video(tmp_path / "v.mp4", seconds=1.0)
    track_id = _add_track(
        client, "video", source, 1.0,
        genres=json.dumps(["j-pop", "r&b", "k-pop", "edm"], ensure_ascii=False),
        tags=json.dumps(["2010s", "chill"]),
    )
    original = client.app.state.ctx.data_dir / "biblioteca" / track_id / "original.mp4"
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    formats = ["mp3", "m4a", "flac", "opus", "wav", "mkv"]
    job = _run(client, [{"track_id": track_id}], formats)

    assert job["status"] == "done", job["items"]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before
    for item in job["items"]:
        found = _tags(_exported(client) / item["output_name"])
        if item["format"] == "wav" and "genre" not in found:
            continue  # ffmpeg no escribe GENRE en WAV en esta versión
        assert found.get("genre") == "J-Pop; R&B; K-Pop; EDM", item["format"]
        assert "2010s" not in found.values()
        assert "tags" not in found


@pytest.mark.parametrize("genres", [None, "no es json", '{"genre": "rock"}', '"rock"', "[]"])
def test_sin_generos_o_json_invalido_no_escribe_genre(client, tmp_path, genres):
    track_id = _audio(client, tmp_path, genres=genres)
    job = _run(client, [{"track_id": track_id}], ["mp3"])

    assert job["status"] == "done", job["items"]
    assert "genre" not in _tags(_exported(client) / job["items"][0]["output_name"])


def test_genero_explicito_gana_y_japones(client, tmp_path):
    track_id = _audio(client, tmp_path, genres=json.dumps(["rock"], ensure_ascii=False))
    job = _run(
        client, [{"track_id": track_id, "metadata": {"genre": "  Electro Pop "}}], ["mp3"]
    )
    assert job["status"] == "done", job["items"]
    found = _tags(_exported(client) / job["items"][0]["output_name"])
    assert found.get("genre") == "Electro Pop"

    japanese = _audio(
        client, tmp_path, genres=json.dumps(["j-pop", "シティポップ"], ensure_ascii=False)
    )
    job = _run(client, [{"track_id": japanese}], ["mp3"])
    assert job["status"] == "done", job["items"]
    found = _tags(_exported(client) / job["items"][0]["output_name"])
    assert found.get("genre") == "J-Pop; シティポップ"


def test_validaciones(client, tmp_path):
    track_id = _audio(client, tmp_path)
    entry = {"track_id": track_id}
    assert _export(client, [entry], ["mp4"]).status_code == 409
    assert _export(client, [{"track_id": "0" * 32}], ["mp3"]).status_code == 404
    for trim in ({"start": 2, "end": 1}, {"start": 0, "end": 99}, {"start": -1, "end": 1}):
        assert _export(client, [{**entry, "trim": trim}], ["mp3"]).status_code == 422
    assert _export(client, [entry], ["exe"]).status_code == 422
    assert _export(client, [entry], []).status_code == 422
    assert _export(client, [{**entry, "metadata": {"genre": "x\x00y"}}], ["mp3"]).status_code == 422
    assert _export(client, [{**entry, "metadata": {"genre": "x" * 301}}], ["mp3"]).status_code == 422
    assert _export(client, [entry], ["mp3"], loudness={"target_lufs": 0}).status_code == 422
    assert _export(client, [entry] * 251, ["mp3", "flac"]).status_code == 422
    assert client.get("/api/jobs").json() == []


def test_un_elemento_fallido_no_detiene_al_siguiente(client, tmp_path):
    bad = tmp_path / "rota.mp3"
    bad.write_bytes(b"no soy audio")
    broken = _add_track(client, "audio", bad, 3.0, title="Rota")
    good = _audio(client, tmp_path)
    job = _run(client, [{"track_id": broken}, {"track_id": good}], ["wav"])
    assert [item["status"] for item in job["items"]] == ["failed", "done"]
    assert job["status"] == "done" and job["items"][0]["error"]


def test_cancelar_exportacion_en_curso(client, tmp_path):
    source = tmp_path / "v.mp4"
    make_video(source, seconds=60)
    track_id = _add_track(client, "video", source, 60.0)
    response = _export(client, [{"track_id": track_id}], ["webm", "mkv"], loudness={"enabled": True})
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + 10
    while client.get(f"/api/jobs/{job_id}").json()["status"] != "running":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert client.post(f"/api/jobs/{job_id}/cancel", json={}).status_code == 202
    job = wait_job(client, job_id, timeout=30)
    assert job["status"] == "cancelled"
    assert {item["status"] for item in job["items"]} == {"cancelled"}
    assert not list(_exported(client).iterdir())
    assert not (client.app.state.ctx.data_dir / "tmp" / job_id).exists()

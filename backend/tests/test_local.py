"""Música local (contrato §12): rutas, enlaces, originales intactos y LUFS."""

from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import local, media, safety

from conftest import make_video, requires_ffmpeg, run_ffmpeg, wait_job


def _tone(path: Path, *extra: str, seconds: float = 5, gain: float = 0.05) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
               "-af", f"volume={gain}", "-metadata", "title=Mi título",
               "-metadata", "genre=Chiptune", *extra, "-y", str(path))
    return path


def _hashes(folder: Path) -> dict:
    return {str(p): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file()}


def _files(client: TestClient) -> dict:
    return {f"{f['folder']}/{f['name']}".lstrip("/"): f["id"]
            for f in client.get("/api/local").json()["files"]}


def _export(client: TestClient, ids: list, **extra) -> dict:
    response = client.post("/api/local/exports", json={"files": ids, **extra})
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"], timeout=60)


def _probe(path: Path) -> dict:
    return safety.ffprobe_json(path)


def _tags(path: Path) -> dict:
    data = _probe(path)
    tags = dict(data["format"].get("tags") or {})
    for stream in data["streams"]:
        if stream["codec_type"] == "audio":
            tags.update(stream.get("tags") or {})
    return {key.lower(): value for key, value in tags.items()}


def _lufs(path: Path) -> float:
    return media.measure_loudness(path, media.Loudness()).input_i


def test_lista_solo_medios_dentro_de_la_carpeta(client, local_dir, tmp_path):
    outside = tmp_path / "fuera"
    outside.mkdir()
    (outside / "secreto.mp3").write_bytes(b"x")
    (local_dir / "Rock").mkdir()
    for name in ("Rock/uno.MP3", "dos.flac", "nota.txt", "virus.exe", "lista.m3u8", ".oculto.mp3"):
        (local_dir / name).write_bytes(b"x")
    os.symlink(outside / "secreto.mp3", local_dir / "enlace.mp3")
    os.symlink(outside, local_dir / "atajo")
    os.symlink(local_dir, local_dir / "Rock" / "bucle")

    body = client.get("/api/local").json()
    assert body["exists"] and not body["truncated"]
    assert [(f["folder"], f["name"], f["ext"]) for f in body["files"]] == [
        ("", "dos.flac", "flac"), ("Rock", "uno.MP3", "mp3")]
    assert all(len(f["id"]) == 32 for f in body["files"])


def test_no_lista_las_carpetas_de_datos_de_la_app(client, local_dir):
    data = local_dir / "musica"
    for name in ("exportados/a.mp3", "biblioteca/x/original.mp3", "propia.mp3"):
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_bytes(b"x")
    (data / "musica.db").write_bytes(b"")
    assert list(_files(client)) == ["musica/propia.mp3"]


def test_tope_de_archivos_y_carpeta_inexistente(client, local_dir, monkeypatch):
    for n in range(4):
        (local_dir / f"{n}.mp3").write_bytes(b"x")
    monkeypatch.setattr(local, "MAX_FILES", 3)
    body = client.get("/api/local").json()
    assert body["truncated"] and len(body["files"]) == 3

    client.app.state.ctx.local.root = local_dir / "no-existe"
    assert client.get("/api/local").json()["exists"] is False


def test_la_api_no_acepta_rutas(client, local_dir):
    (local_dir / "a.mp3").write_bytes(b"x")
    for bad in ("../../etc/passwd", "/etc/passwd", "a.mp3", "0" * 32):
        response = client.post("/api/local/exports", json={"files": [bad]})
        assert response.status_code == 404, bad
    assert client.post("/api/local/..%2F..%2Fetc/loudness", json={}).status_code in (404, 405)
    good = _files(client)["a.mp3"]
    for body in ({"files": [good], "path": "/etc"}, {"files": [good], "format": "exe"},
                 {"files": []}, {"files": [good], "target_lufs": 0}, {"files": [good] * 501}):
        assert client.post("/api/local/exports", json=body).status_code == 422, body
    assert client.post(f"/api/local/{good}/loudness", json={},
                       headers={"Origin": "http://ajena.example"}).status_code == 403
    assert client.get("/api/jobs").json() == []


@requires_ffmpeg
def test_iguala_volumen_conserva_carpetas_metadatos_y_originales(client, local_dir):
    _tone(local_dir / "Discos" / "Uno" / "bajo.mp3", "-metadata", "track=3")
    _tone(local_dir / "alto.flac", gain=6)
    _tone(local_dir / "voz.opus", "-c:a", "libopus")
    _tone(local_dir / "nota.ogg", "-c:a", "libvorbis")
    _tone(local_dir / "mono.m4a", "-c:a", "aac")
    _tone(local_dir / "plano.wav")
    before = _hashes(local_dir)
    ids = _files(client)

    job = _export(client, list(ids.values()), target_lufs=-16)

    assert job["status"] == "done" and job["failed"] == 0, job["items"]
    copies = {name: re.sub(r"(\.[^.]+)$", r" (2)\1", name) for name in ids}  # junto al original
    assert sorted(item["output_name"] for item in job["items"]) == sorted(copies.values())
    for name, copy in copies.items():
        result = local_dir / copy
        assert _lufs(result) == pytest.approx(-16, abs=1), name
        tags = _tags(result)
        assert tags["title"] == "Mi título", (name, tags)
        if not name.endswith(".wav"):
            assert tags["genre"] == "Chiptune", (name, tags)
    assert {k: v for k, v in _hashes(local_dir).items() if k in before} == before  # originales intactos
    assert not list((client.app.state.ctx.data_dir / "tmp").iterdir())

    # Repetir no pisa lo ya exportado.
    again = _export(client, [ids["alto.flac"]])
    assert again["items"][0]["output_name"] == "alto (3).flac"


@requires_ffmpeg
@pytest.mark.parametrize("source", ["a.ogg", "a.mp3"])
def test_cambiar_de_formato_conserva_etiquetas(client, local_dir, source):
    _tone(local_dir / source, *(["-c:a", "libvorbis"] if source.endswith("ogg") else []))
    ids = list(_files(client).values())
    for fmt in ("mp3", "opus", "m4a"):
        job = _export(client, ids, format=fmt)
        assert job["status"] == "done", job["items"]
        result = local_dir / job["items"][0]["output_name"]
        assert _tags(result)["title"] == "Mi título", fmt


@requires_ffmpeg
@pytest.mark.parametrize("name,codec", [("c.mp3", []), ("c.m4a", ["-c:a", "aac"]), ("c.flac", [])])
def test_conserva_la_portada(client, local_dir, tmp_path, name, codec):
    plain = _tone(tmp_path / f"sin{Path(name).suffix}", *codec)
    cover = tmp_path / "c.jpg"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", str(cover))
    run_ffmpeg("-i", str(plain), "-i", str(cover), "-map", "0", "-map", "1", "-c", "copy",
               "-disposition:v:0", "attached_pic", str(local_dir / name))
    for fmt in ("keep", "opus"):
        job = _export(client, list(_files(client).values()), format=fmt)
        assert job["status"] == "done", job["items"]
        result = local_dir / job["items"][0]["output_name"]
        assert any(s.get("disposition", {}).get("attached_pic") for s in _probe(result)["streams"]), fmt


@requires_ffmpeg
def test_video_grande_no_se_recodifica_ni_se_reduce(client, local_dir):
    run_ffmpeg("-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=5:duration=4",
               "-f", "lavfi", "-i", "sine=duration=4", "-c:v", "mpeg4", "-c:a", "aac",
               str(local_dir / "clip.mp4"))
    job = _export(client, list(_files(client).values()))
    assert job["status"] == "done", job["items"]
    info = media.probe(local_dir / "clip (2).mp4")
    assert (info.vcodec, info.width, info.height) == ("mpeg4", 1920, 1080)


@requires_ffmpeg
def test_archivos_no_confiables_fallan_uno_a_uno(client, local_dir, tmp_path):
    hidden = _tone(tmp_path / "secreto.wav")
    (local_dir / "lista.mp3").write_text(f"#EXTM3U\n#EXTINF:5,\nfile://{hidden}\n")
    (local_dir / "basura.flac").write_bytes(b"no soy audio")
    _tone(local_dir / "silencio.flac", gain=0)
    ids = _files(client)

    job = _export(client, [ids["basura.flac"], ids["lista.mp3"], ids["silencio.flac"]])

    assert [item["status"] for item in job["items"]] == ["failed", "failed", "done"], job["items"]
    assert all(item["error"] for item in job["items"][:2])
    assert sorted(p.name for p in local_dir.rglob("*") if p.is_file()) == [
        "basura.flac", "lista.mp3", "silencio (2).flac", "silencio.flac"]


@requires_ffmpeg
def test_cambiado_por_un_enlace_despues_de_listar(client, local_dir, tmp_path):
    outside = _tone(tmp_path / "fuera.mp3")
    _tone(local_dir / "a.mp3")
    ident = _files(client)["a.mp3"]
    (local_dir / "a.mp3").unlink()
    os.symlink(outside, local_dir / "a.mp3")
    assert client.post(f"/api/local/{ident}/loudness", json={}).status_code in (404, 409)
    job = _export(client, [ident])
    assert job["status"] == "failed" and "enlace" in job["items"][0]["error"]


@requires_ffmpeg
def test_mide_el_volumen_bajo_demanda(client, local_dir, monkeypatch):
    _tone(local_dir / "a.wav")
    _tone(local_dir / "mudo.wav", gain=0)
    (local_dir / "rota.mp3").write_bytes(b"no")
    ids = _files(client)
    calls = []
    real = media.measure_loudness
    monkeypatch.setattr(media, "measure_loudness", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    url = f"/api/local/{ids['a.wav']}/loudness"

    lufs = client.post(url, json={}).json()["lufs"]
    assert lufs == pytest.approx(_lufs(local_dir / "a.wav"), abs=0.2)
    calls.clear()
    assert client.post(url, json={}).json()["lufs"] == lufs and not calls
    assert client.post(f"/api/local/{ids['mudo.wav']}/loudness", json={}).json() == {"lufs": None}
    assert client.post(f"/api/local/{ids['rota.mp3']}/loudness", json={}).status_code == 409


@requires_ffmpeg
def test_cancelar_el_lote(client, local_dir):
    for name in ("a.mp4", "b.mp4"):
        make_video(local_dir / name, seconds=60)
    ids = list(_files(client).values())
    job_id = client.post("/api/local/exports", json={"files": ids, "format": "webm"}).json()["job_id"]
    deadline = time.monotonic() + 10
    while client.get(f"/api/jobs/{job_id}").json()["status"] != "running":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert client.post(f"/api/jobs/{job_id}/cancel", json={}).status_code == 202
    job = wait_job(client, job_id, timeout=30)
    assert {item["status"] for item in job["items"]} == {"cancelled"}
    assert sorted(p.name for p in local_dir.rglob("*.*")) == ["a.mp4", "b.mp4"]  # sin copias ni temporales

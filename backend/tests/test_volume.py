"""Volumen manual en dB: lo exportado cambia lo pedido, y el pico real."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import media

from conftest import requires_ffmpeg, run_ffmpeg, wait_job
from test_exports import _add_track

pytestmark = requires_ffmpeg


def _tone(path: Path, source: str = "sine=frequency=440:duration=2", *extra: str) -> Path:
    run_ffmpeg("-f", "lavfi", "-i", source, *extra, "-y", str(path))
    return path


def _peak(path: Path) -> float:
    return media.peaks(path, media.probe(path).duration)["peak_db"]


def _local_id(client: TestClient, name: str) -> str:
    return next(f["id"] for f in client.get("/api/local").json()["files"] if f["name"] == name)


def _done(client: TestClient, response) -> dict:
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"], timeout=60)
    assert job["status"] == "done" and not job["failed"], job["items"]
    return job


@pytest.mark.parametrize("gain_db", [-12, 0, 6])
def test_la_biblioteca_exporta_con_la_ganancia_pedida(client, tmp_path, gain_db):
    source = _tone(tmp_path / "a.wav")
    track_id = _add_track(client, "audio", source, 2.0)
    body = {"tracks": [{"track_id": track_id}], "formats": ["wav"],
            "loudness": {"enabled": True, "mode": "manual", "gain_db": gain_db}}
    job = _done(client, client.post("/api/exports", json=body))
    result = client.app.state.ctx.local.root / job["items"][0]["output_name"]
    assert _peak(result) - _peak(source) == pytest.approx(gain_db, abs=0.1)


@pytest.mark.parametrize("gain_db", [-20, 12])
@pytest.mark.parametrize("name", ["a.wav", "a.flac", "a.mp3"])
def test_archivos_propios_con_la_ganancia_pedida(client, local_dir, name, gain_db):
    source = _tone(local_dir / name)
    before = source.read_bytes()
    body = {"files": [_local_id(client, name)], "mode": "manual", "gain_db": gain_db}
    job = _done(client, client.post("/api/local/exports", json=body))
    result = client.app.state.ctx.local.root / job["items"][0]["output_name"]
    assert _peak(result) - _peak(source) == pytest.approx(gain_db, abs=0.5)
    assert source.read_bytes() == before


def test_rango_y_ganancia_obligatoria(client, local_dir, tmp_path):
    _tone(local_dir / "a.wav")
    ident = _local_id(client, "a.wav")
    track_id = _add_track(client, "audio", _tone(tmp_path / "b.wav"), 2.0)
    for gain, status in ((-30.1, 422), (12.1, 422), ("mucho", 422), (None, 422)):
        volume = {"mode": "manual", **({} if gain is None else {"gain_db": gain})}
        local = client.post("/api/local/exports", json={"files": [ident], **volume})
        library = client.post("/api/exports", json={
            "tracks": [{"track_id": track_id}], "formats": ["wav"],
            "loudness": {"enabled": True, **volume}})
        assert (local.status_code, library.status_code) == (status, status), gain
    assert client.get("/api/jobs").json() == []


def test_onda_y_medio_de_un_archivo_propio(client, local_dir):
    source = _tone(local_dir / "a.wav")
    ident = _local_id(client, "a.wav")

    body = client.get(f"/api/local/{ident}/peaks").json()
    assert body["duration"] == pytest.approx(2, abs=0.05)
    assert body["peak_db"] == pytest.approx(-18.06, abs=0.1)  # el seno de lavfi es 1/8
    assert max(body["peaks"]) == pytest.approx(0.125, abs=0.01)

    whole = client.get(f"/api/local/{ident}/media")
    assert whole.status_code == 200 and whole.content == source.read_bytes()
    assert whole.headers["content-type"].startswith("audio/")
    part = client.get(f"/api/local/{ident}/media", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100


def test_onda_y_medio_rechazan_ids_y_archivos_malos(client, local_dir):
    (local_dir / "rota.mp3").write_bytes(b"no soy audio")
    ident = _local_id(client, "rota.mp3")
    for end in ("peaks", "media"):
        assert client.get(f"/api/local/{'0' * 32}/{end}").status_code == 404
        assert client.get(f"/api/local/{ident}/{end}").status_code == 409


def test_el_pico_es_el_del_original_no_el_de_la_onda(client, local_dir):
    # Un tono agudo desaparece al remuestrear a 8 kHz para dibujar.
    _tone(local_dir / "agudo.wav", "sine=frequency=12000:duration=1:sample_rate=48000",
          "-af", "volume=6")
    _tone(local_dir / "mudo.wav", "anullsrc=duration=1")
    body = client.get(f"/api/local/{_local_id(client, 'agudo.wav')}/peaks").json()
    assert body["peak_db"] == pytest.approx(-2.5, abs=0.2)
    assert sorted(body["peaks"])[-2] < 0.02  # el primer bloque es el arranque del filtro
    assert client.get(f"/api/local/{_local_id(client, 'mudo.wav')}/peaks").json()["peak_db"] is None

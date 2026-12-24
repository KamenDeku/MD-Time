"""Fase 10: convertir a FLAC y completar metadatos, con ffmpeg real y sin red."""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import threading
import time
from collections import namedtuple
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import APIC, ID3, TIT2, TPE1
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.wave import WAVE

from app import downloads, flac, local, media, safety
from app.main import create_app

from conftest import FFMPEG, TINY_JPEG, make_video, requires_ffmpeg, run_ffmpeg, wait_job

pytestmark = requires_ffmpeg

ORIGIN = {"Origin": "http://127.0.0.1:8765"}


def tone(path: Path, *codec: str, seconds: float = 1.0, rate: int = 44100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={rate}:duration={seconds}",
               "-ac", "2", *codec, "-y", str(path))
    return path


def pcm(path: Path, fmt: str = "f64le") -> str:
    out = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-map", "0:a:0",
                          "-c:a", f"pcm_{fmt}", "-f", fmt, "-"], capture_output=True, check=True)
    return hashlib.md5(out.stdout).hexdigest()


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and not p.is_symlink()}


@pytest.fixture
def searches() -> list:
    return []


@pytest.fixture
def thumbnails(tmp_path: Path) -> dict:
    image = tmp_path / "mini.png"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=64x36", "-frames:v", "1", "-y", str(image))
    return {"data": image.read_bytes(), "asked": []}


@pytest.fixture
def client(tmp_path: Path, searches, thumbnails):
    def searcher(query):
        searches.append(query)
        return [
            {"title": "Canción OP", "channel": "Canal Uno", "url": "https://www.youtube.com/watch?v=abcdefghijk"},
            {"title": "Ajeno", "channel": "X", "url": "https://malo.example/watch?v=abcdefghijk"},
        ]

    def fetch(video):
        thumbnails["asked"].append(video)
        if video.startswith("zz"):
            raise OSError("sin red")
        return thumbnails["data"]

    app = create_app(data_dir=tmp_path / "datos", searcher=searcher, thumbnail_fetcher=fetch)
    with TestClient(app, base_url="http://127.0.0.1:8765") as test_client:
        app.state.ctx.identifier.pause = 0
        yield test_client


def listing(client, **params) -> dict:
    response = client.get("/api/flac/files", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(client) -> dict:
    return {f"{f['folder']}/{f['name']}".lstrip("/"): f["id"] for f in listing(client)["files"]}


def convert(client, *files) -> dict:
    response = client.post("/api/flac/jobs", json={"files": list(files)})
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"], timeout=60)


def one(client, name: str, **fields) -> dict:
    return convert(client, {"id": ids(client)[name], **fields})["items"][0]


# -- conversión ---------------------------------------------------------------

def test_wav_se_convierte_conserva_y_escribe_metadatos(client, local_dir):
    source = tone(local_dir / "KR W" / "Cancion.wav", "-c:a", "pcm_s16le",
                  "-metadata", "artist=Aya", "-metadata", "genre=Tokusatsu")
    before = pcm(source)
    item = one(client, "KR W/Cancion.wav", title="Título", album="KR W",
               album_artist="Canal Uno", comment="https://www.youtube.com/watch?v=abcdefghijk")
    assert item["status"] == "done", item
    target = source.with_suffix(".flac")
    assert not source.exists() and pcm(target) == before
    tags = FLAC(target)
    assert tags["title"] == ["Título"] and tags["album"] == ["KR W"] and tags["artist"] == ["Aya"]
    assert tags["albumartist"] == ["Canal Uno"] and tags["genre"] == ["Tokusatsu"]
    assert tags["comment"] == ["https://www.youtube.com/watch?v=abcdefghijk"]
    assert sorted(p.name for p in target.parent.iterdir()) == ["Cancion.flac"]


@pytest.mark.parametrize("codec,compare", [
    ("pcm_u8", "f64le"), ("pcm_s24le", "f64le"), ("adpcm_ms", "s16le"), ("pcm_alaw", "s16le"),
])
def test_otras_profundidades_sin_perdida(client, local_dir, codec, compare):
    source = tone(local_dir / "a.wav", "-c:a", codec)
    before = pcm(source, compare)
    item = one(client, "a.wav")
    assert item["status"] == "done", item
    assert pcm(local_dir / "a.flac", compare) == before


def test_flotante_exacto_se_convierte(client, local_dir):
    base = tone(local_dir / "base.wav", "-c:a", "pcm_s16le")
    source = local_dir / "f.wav"
    run_ffmpeg("-i", str(base), "-c:a", "pcm_f32le", str(source))
    base.unlink()
    before = pcm(source)
    assert one(client, "f.wav")["status"] == "done"
    assert pcm(local_dir / "f.flac") == before


@pytest.mark.parametrize("codec,reason", [("pcm_f32le", "flotante"), ("pcm_s32le", "24 bits")])
def test_lo_que_flac_no_guarda_se_omite(client, local_dir, codec, reason):
    source = local_dir / "a.wav"
    # Muestras que usan más de 24 bits.
    run_ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-af",
               "aformat=sample_fmts=dbl,volume=0.3333:precision=double", "-c:a", codec, str(source))
    before = snapshot(local_dir)
    item = one(client, "a.wav")
    assert item["status"] == "skipped" and reason in item["error"], item
    assert snapshot(local_dir) == before


@pytest.mark.parametrize("extra", [[], ["-write_xing", "0"]])
def test_mp3_con_portada_y_etiquetas(client, local_dir, extra):
    source = tone(local_dir / "a.mp3", "-c:a", "libmp3lame", "-q:a", "4", *extra)
    tags = ID3(source)
    tags.add(TIT2(encoding=3, text="Vieja"))
    tags.add(TPE1(encoding=3, text=["Aya", "Bo"]))
    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=TINY_JPEG))
    tags.save()
    before = pcm(source, "s16le")
    item = one(client, "a.mp3", album="W")
    assert item["status"] == "done", item
    made = FLAC(local_dir / "a.flac")
    assert made["title"] == ["Vieja"] and made["artist"] == ["Aya", "Bo"] and made["album"] == ["W"]
    assert [p.data for p in made.pictures] == [TINY_JPEG]
    assert pcm(local_dir / "a.flac", "s16le") == before and not source.exists()


@pytest.mark.parametrize("codec", ["aac", "alac"])
def test_m4a(client, local_dir, codec):
    source = tone(local_dir / "a.m4a", "-c:a", codec, "-metadata", "album_artist=Canal")
    tags = MP4(source)
    tags["covr"] = [MP4Cover(TINY_JPEG)]
    tags["----:com.apple.iTunes:MOOD"] = [MP4FreeForm(b"feliz")]
    tags.save()
    item = one(client, "a.m4a")
    assert item["status"] == "done", item
    made = FLAC(local_dir / "a.flac")
    assert made["albumartist"] == ["Canal"] and made["mood"] == ["feliz"]
    assert made.pictures[0].data == TINY_JPEG
    assert "major_brand" not in made


def test_wav_con_id3_y_texto_latin1(client, local_dir):
    source = tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    audio = WAVE(source)
    audio.add_tags()
    audio.tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=TINY_JPEG))
    audio.save()
    value = b"Canci\xf3n\x00"
    info = b"INFOIART" + struct.pack("<I", len(value)) + value
    data = source.read_bytes() + b"LIST" + struct.pack("<I", len(info)) + info
    source.write_bytes(data[:4] + struct.pack("<I", len(data) - 8) + data[8:])
    item = one(client, "a.wav")
    assert item["status"] == "done", item
    made = FLAC(local_dir / "a.flac")
    assert made["artist"] == ["Canción"] and made.pictures[0].data == TINY_JPEG


def test_wav_con_audio_que_no_se_leeria_se_omite(client, local_dir):
    source = tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    data = bytearray(source.read_bytes())
    at = data.index(b"data")
    data[at + 4:at + 8] = struct.pack("<I", 1000)  # cabecera sin cerrar
    source.write_bytes(data)
    before = snapshot(local_dir)
    assert one(client, "a.wav")["status"] == "skipped"
    assert snapshot(local_dir) == before


@pytest.mark.parametrize("other", ["a.flac", "A.FLAC"])
def test_nunca_pisa_un_flac(client, local_dir, other):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    (local_dir / other).write_bytes(b"otro")
    before = snapshot(local_dir)
    item = one(client, "a.wav")
    assert item["status"] == "skipped" and "Ya existe" in item["error"]
    assert snapshot(local_dir) == before


def test_lote_resumen_y_mp4_fuera(client, local_dir):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    tone(local_dir / "b.mp3", "-c:a", "libmp3lame")
    (local_dir / "rota.wav").write_bytes(b"RIFF no es audio")
    make_video(local_dir / "v.mp4")
    found = ids(client)
    assert set(found) == {"a.wav", "b.mp3", "rota.wav"}
    job = convert(client, *[{"id": i} for i in found.values()])
    assert job["status"] == "done" and job["total"] == 3
    assert sorted(i["status"] for i in job["items"]) == ["done", "done", "skipped"]
    assert all(i["error"] and str(local_dir) not in i["error"]
               for i in job["items"] if i["status"] == "skipped")
    assert sorted(p.name for p in local_dir.iterdir()) == ["a.flac", "b.flac", "rota.wav", "v.mp4"]


def test_cambiado_desde_el_listado(client, local_dir):
    source = tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    ident = ids(client)["a.wav"]
    os.utime(source, ns=(1, 1))
    job = convert(client, {"id": ident})
    assert job["items"][0]["status"] == "skipped" and source.exists()


def test_id_sin_listar_y_rutas(client, local_dir):
    for bad in ("../a.wav", "0" * 32):
        assert client.post("/api/flac/jobs", json={"files": [{"id": bad}]}).status_code == 409
    assert client.post("/api/flac/jobs", json={"files": [{"id": "a", "path": "/etc"}]}).status_code == 422


def test_enlaces_no_se_listan_ni_se_siguen(client, local_dir, tmp_path):
    outside = tone(tmp_path / "fuera" / "x.wav", "-c:a", "pcm_s16le")
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    (local_dir / "enlace.wav").symlink_to(outside)
    (local_dir / "carpeta").symlink_to(outside.parent)
    found = ids(client)
    assert set(found) == {"a.wav"}
    (local_dir / "a.wav").unlink()
    (local_dir / "a.wav").symlink_to(outside)  # cambiado por un enlace tras listar
    job = convert(client, {"id": found["a.wav"]})
    assert job["items"][0]["status"] == "skipped"
    assert outside.exists() and not outside.with_suffix(".flac").exists()


def test_espacio_insuficiente(client, local_dir, monkeypatch):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    found = ids(client)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(10, 10, 0))
    response = client.post("/api/flac/jobs", json={"files": [{"id": found["a.wav"]}]})
    assert response.status_code == 409 and response.json()["error"]["code"] == "insufficient_space"


# -- fallos y cancelación -----------------------------------------------------

def _process(local_dir: Path, name: str, report=lambda **kw: None, cancel=None):
    library = local.LocalLibrary(local_dir)
    stat = (local_dir / name).stat()
    spec = {"rel": name, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "fields": {"title": "T"}}
    return flac.process(library, spec, None, report, cancel or threading.Event(), threading.RLock())


@pytest.mark.parametrize("stage", ["encoding", "verifying"])
def test_cancelar_deja_todo_como_estaba(local_dir, stage):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le", seconds=3)
    before = snapshot(local_dir)
    cancel = threading.Event()

    def report(**values):
        if values.get("stage") == stage:
            cancel.set()

    with pytest.raises(media.Cancelled):
        _process(local_dir, "a.wav", report, cancel)
    assert snapshot(local_dir) == before


def test_md5_distinto_no_borra(local_dir, monkeypatch):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    before = snapshot(local_dir)
    answers = iter([("uno", 16), ("otro", 16)])
    monkeypatch.setattr(flac, "_pcm", lambda *a, **k: next(answers))
    with pytest.raises(flac.Skip):
        _process(local_dir, "a.wav")
    assert snapshot(local_dir) == before


@pytest.mark.parametrize("broken", ["_write_tags", "_sync"])
def test_fallo_a_medias_no_deja_temporales(local_dir, monkeypatch, broken):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    before = snapshot(local_dir)

    def fail(*args):
        raise OSError(28, "sin espacio")

    monkeypatch.setattr(flac, broken, fail)
    with pytest.raises(OSError):
        _process(local_dir, "a.wav")
    assert snapshot(local_dir) == before


def test_original_en_uso_se_deja_como_estaba(local_dir, monkeypatch):
    source = tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    before = snapshot(local_dir)
    real = os.rename

    def locked(path, target, *args, **kwargs):
        if Path(path) == source.resolve():  # en Windows un archivo abierto no se renombra
            raise PermissionError(13, "en uso")
        return real(path, target, *args, **kwargs)

    monkeypatch.setattr(os, "rename", locked)
    with pytest.raises(flac.Skip, match="abierto"):
        _process(local_dir, "a.wav")
    assert snapshot(local_dir) == before


def test_restos_de_una_caida_se_limpian(local_dir):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    (local_dir / f".mdtime-{'0' * 32}.part").write_bytes(b"resto")
    (local_dir / ".mdtime-mio.part").write_bytes(b"ajeno")
    assert _process(local_dir, "a.wav") == "a.flac"
    assert sorted(p.name for p in local_dir.iterdir()) == [".mdtime-mio.part", "a.flac"]


# -- el original cambia justo antes de reemplazarlo ----------------------------

def _swap_after_check(monkeypatch, source: Path, new: Path) -> None:
    """Sustituye ``source`` por ``new`` tras la última comprobación."""
    real, calls, stat = flac._unchanged, [], source.stat()
    os.utime(new, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # solo la identidad lo distingue

    def swapping(library, spec):
        path = real(library, spec)
        calls.append(1)
        if len(calls) == 2:
            os.replace(new, source)
        return path

    monkeypatch.setattr(flac, "_unchanged", swapping)


@pytest.mark.parametrize("name,codec", [("a.wav", "pcm_s16le"), ("a.flac", "flac")])
def test_no_borra_un_original_cambiado_al_final(local_dir, tmp_path, monkeypatch, name, codec):
    source = tone(local_dir / name, "-c:a", codec)
    other = tone(tmp_path / f"otro-{name}", "-c:a", codec, seconds=2)
    expected = other.read_bytes()
    _swap_after_check(monkeypatch, source, other)
    with pytest.raises(flac.Skip, match="cambió"):
        _process(local_dir, name)
    assert sorted(p.name for p in local_dir.iterdir()) == [name]
    assert source.read_bytes() == expected


@pytest.mark.parametrize("name,codec", [("a.wav", "pcm_s16le"), ("a.flac", "flac")])
def test_fallo_tras_apartar_devuelve_el_original(local_dir, monkeypatch, name, codec):
    tone(local_dir / name, "-c:a", codec)
    before = snapshot(local_dir)
    real = flac._move

    def fail(source, target):
        if source.suffix == ".part":
            raise OSError(28, "sin espacio")
        real(source, target)

    monkeypatch.setattr(flac, "_move", fail)
    with pytest.raises(OSError):
        _process(local_dir, name)
    assert snapshot(local_dir) == before


@pytest.mark.parametrize("name,codec", [("a.wav", "pcm_s16le"), ("a.flac", "flac")])
def test_original_que_no_se_puede_borrar_vuelve(local_dir, monkeypatch, name, codec):
    tone(local_dir / name, "-c:a", codec)
    before = snapshot(local_dir)
    real, failed = os.unlink, []

    def locked(path, *args, **kwargs):
        if str(path).endswith(".orig") and not failed:
            failed.append(path)
            raise PermissionError(13, "solo lectura")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", locked)
    with pytest.raises(flac.Skip, match="abierto"):
        _process(local_dir, name)
    assert snapshot(local_dir) == before


@pytest.mark.parametrize("name,codec", [("a.wav", "pcm_s16le"), ("a.flac", "flac")])
def test_si_el_nombre_se_ocupa_queda_en_cuarentena(local_dir, monkeypatch, name, codec):
    source = tone(local_dir / name, "-c:a", codec)
    original = source.read_bytes()
    real = os.rename

    def occupy(path, target, *args, **kwargs):
        real(path, target, *args, **kwargs)
        if str(target).endswith(".orig"):
            os.utime(target, ns=(0, 0))  # además, ya no es el que se listó
            Path(path).write_bytes(b"recien llegado")

    monkeypatch.setattr(os, "rename", occupy)
    with pytest.raises(flac.Skip, match=r"\.orig") as failure:
        _process(local_dir, name)
    assert source.read_bytes() == b"recien llegado"
    [held] = local_dir.glob(".mdtime-*.orig")
    assert held.name in str(failure.value) and held.read_bytes() == original
    assert not list(local_dir.glob("*.part")) and (name == "a.flac" or not (local_dir / "a.flac").exists())


def _held(folder: Path, token: str, original: str, data: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f".mdtime-{token * 32}.name").write_text(original, encoding="utf-8")
    held = folder / f".mdtime-{token * 32}.orig"
    held.write_bytes(data)
    return held


def test_restos_apartados_vuelven_o_se_informan(client, local_dir):
    _held(local_dir / "sub", "1", "Vuelve.wav", b"libre")
    taken = _held(local_dir, "2", "ocupado.wav", b"apartado")
    (local_dir / "ocupado.wav").write_bytes(b"nuevo")
    unsafe = _held(local_dir, "3", "../fuera.wav", b"raro")
    (local_dir / f".mdtime-{'4' * 32}.name").write_text("x.wav")
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")

    assert sorted(ids(client)) == ["a.wav", "ocupado.wav"]  # los apartados no se listan
    job = convert(client, {"id": ids(client)["a.wav"]})

    assert (local_dir / "sub" / "Vuelve.wav").read_bytes() == b"libre"
    assert taken.read_bytes() == b"apartado" and unsafe.read_bytes() == b"raro"
    assert (local_dir / "ocupado.wav").read_bytes() == b"nuevo"
    assert not (local_dir.parent / "fuera.wav").exists()
    assert not (local_dir / f".mdtime-{'4' * 32}.name").exists()
    report = {item["label"]: (item["status"], item["error"]) for item in job["items"]}
    assert set(report) == {"a.wav", taken.name, unsafe.name}
    assert report["a.wav"][0] == "done" and report[taken.name][0] == "skipped"
    assert "ocupado.wav" in report[taken.name][1]


# -- enlaces y otras cosas que no son archivos --------------------------------

@pytest.fixture
def outside(tmp_path: Path) -> Path:
    path = tmp_path / "outside.wav"
    path.write_bytes(b"de fuera")
    return path


def test_no_restaura_un_orig_enlazado(local_dir, outside):
    held = local_dir / f".mdtime-{'1' * 32}.orig"
    held.symlink_to(outside)
    held.with_suffix(".name").write_text("restored.wav")

    [(label, reason)] = flac.recover(local_dir)

    assert label == held.name and "normal" in reason
    assert not os.path.lexists(local_dir / "restored.wav")
    assert held.is_symlink() and held.with_suffix(".name").exists()
    assert outside.read_bytes() == b"de fuera"


def test_no_sigue_una_nota_enlazada(local_dir, tmp_path):
    note = tmp_path / "nota.txt"
    note.write_text("restored.wav")
    held = local_dir / f".mdtime-{'1' * 32}.orig"
    held.write_bytes(b"apartado")
    held.with_suffix(".name").symlink_to(note)

    assert [label for label, _ in flac.recover(local_dir)] == [held.name]
    assert held.read_bytes() == b"apartado" and held.with_suffix(".name").is_symlink()
    assert not (local_dir / "restored.wav").exists()


def test_no_lee_una_nota_enorme(local_dir):
    held = _held(local_dir, "1", "x" * 5000 + ".wav", b"apartado")
    assert [label for label, _ in flac.recover(local_dir)] == [held.name]
    assert held.exists() and held.with_suffix(".name").exists()


def test_una_nota_suelta_que_no_es_archivo_no_se_borra(local_dir, outside):
    link = local_dir / f".mdtime-{'1' * 32}.name"
    link.symlink_to(outside)
    folder = local_dir / f".mdtime-{'2' * 32}.orig"
    folder.mkdir()

    assert sorted(label for label, _ in flac.recover(local_dir)) == [link.name, folder.name]
    assert link.is_symlink() and folder.is_dir()


def test_la_limpieza_no_toca_un_part_que_no_es_archivo(local_dir, outside):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    link = local_dir / f".mdtime-{'0' * 32}.part"
    link.symlink_to(outside)
    (local_dir / f".mdtime-{'1' * 32}.part").mkdir()

    assert _process(local_dir, "a.wav") == "a.flac"
    assert link.is_symlink() and outside.read_bytes() == b"de fuera"


@pytest.mark.parametrize("name,codec", [("a.wav", "pcm_s16le"), ("a.flac", "flac")])
def test_un_enlace_puesto_al_final_vuelve_como_enlace(local_dir, tmp_path, monkeypatch, name, codec):
    source = tone(local_dir / name, "-c:a", codec)
    other = tone(tmp_path / f"otro-{name}", "-c:a", codec, seconds=2)
    expected = other.read_bytes()
    link = tmp_path / "enlace"
    link.symlink_to(other)
    real, calls = flac._unchanged, []

    def swapping(library, spec):
        path = real(library, spec)
        calls.append(1)
        if len(calls) == 2:
            os.replace(link, source)
        return path

    monkeypatch.setattr(flac, "_unchanged", swapping)
    with pytest.raises(flac.Skip, match="cambió"):
        _process(local_dir, name)
    assert source.is_symlink() and other.read_bytes() == expected and other.stat().st_nlink == 1
    assert sorted(p.name for p in local_dir.iterdir()) == [name]


# -- FLAC existente -----------------------------------------------------------

def test_actualizar_flac_sin_recodificar(client, local_dir):
    source = tone(local_dir / "a.flac", "-c:a", "flac", "-metadata", "comment=viejo")
    audio = FLAC(source)
    audio["artist"] = ["Aya"]
    audio.save()
    frames = lambda: source.read_bytes()[-2000:]
    before, tail = pcm(source), frames()
    item = one(client, "a.flac", album="W", album_artist="Canal", comment="nuevo",
               video_id="abcdefghijk")
    assert item["status"] == "done", item
    made = FLAC(source)
    assert made["artist"] == ["Aya"] and made["album"] == ["W"] and made["comment"] == ["nuevo"]
    assert "description" not in made and made.pictures[0].mime == "image/jpeg"
    assert pcm(source) == before and frames() == tail
    assert client.get(f"/api/flac/files/{ids(client)['a.flac']}").json()["comment"] == "nuevo"
    assert client.get(f"/api/flac/files/{ids(client)['a.flac']}").json()["album_artist"] == "Canal"


def test_flac_sin_cambios(client, local_dir):
    tone(local_dir / "a.flac", "-c:a", "flac")
    before = snapshot(local_dir)
    assert one(client, "a.flac")["status"] == "skipped"
    assert snapshot(local_dir) == before


# -- listado, candidatos y portadas -------------------------------------------

def test_listar_y_filtrar(client, local_dir):
    tone(local_dir / "KR W" / "Canción uno.wav", "-c:a", "pcm_s16le")
    tone(local_dir / "Otra" / "dos.mp3", "-c:a", "libmp3lame")
    body = listing(client, q="cancion kr")
    assert [f["name"] for f in body["files"]] == ["Canción uno.wav"]
    assert body["counts"] == {"wav": 1, "mp3": 1, "m4a": 0, "flac": 0} and body["free"] > 0
    assert [f["name"] for f in listing(client, ext=["mp3", "m4a"])["files"]] == ["dos.mp3"]
    assert client.get("/api/flac/files", params={"ext": "mp4"}).status_code == 422
    tags = client.get(f"/api/flac/files/{body['files'][0]['id']}").json()
    assert tags["title"] is None and tags["has_cover"] is False and tags["duration"] > 0.9


def test_candidatos_con_cache(client, local_dir, searches, thumbnails):
    tone(local_dir / "Luz de luna.wav", "-c:a", "pcm_s16le")
    ident = ids(client)["Luz de luna.wav"]
    empty = client.post("/api/flac/candidates", json={"ids": [ident]}).json()["files"][0]
    assert empty == {"id": ident, "searched": False, "origin": empty["origin"], "candidates": []}
    for _ in range(2):
        assert client.post("/api/flac/search", json={"ids": [ident]}).status_code == 202
        for _ in range(200):
            if client.get("/api/flac/search").json()["status"] != "running":
                break
            time.sleep(0.02)
    assert searches == ["Luz de luna"]
    assert client.get("/api/names/identify").json()["status"] == "idle"
    found = client.post("/api/flac/candidates", json={"ids": [ident]}).json()["files"][0]
    assert found["searched"] and found["candidates"] == [{
        "video_id": "abcdefghijk", "title": "Canción OP", "channel": "Canal Uno",
        "url": "https://www.youtube.com/watch?v=abcdefghijk",
        "thumbnail": "https://i.ytimg.com/vi/abcdefghijk/mqdefault.jpg",
    }]
    assert thumbnails["asked"] == [], "la miniatura solo se baja al aplicar"


def test_portada_de_miniatura_y_fallo_de_red(client, local_dir, thumbnails):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    tone(local_dir / "b.wav", "-c:a", "pcm_s16le")
    found = ids(client)
    job = convert(client, {"id": found["a.wav"], "video_id": "abcdefghijk"},
                  {"id": found["b.wav"], "video_id": "zzzzzzzzzzz"})
    assert [i["status"] for i in job["items"]] == ["done", "skipped"]
    assert FLAC(local_dir / "a.flac").pictures[0].data.startswith(b"\xff\xd8\xff")
    assert (local_dir / "b.wav").exists() and not (local_dir / "b.flac").exists()
    bad = client.post("/api/flac/jobs", json={"files": [{"id": found["b.wav"], "video_id": "../x"}]})
    assert bad.status_code == 422


def test_portada_subida(client, local_dir, thumbnails):
    tone(local_dir / "a.wav", "-c:a", "pcm_s16le")
    png = {**ORIGIN, "Content-Type": "image/png"}
    assert client.put("/api/flac/cover", content=b"no es imagen", headers=png).status_code == 422
    assert client.put("/api/flac/cover", content=thumbnails["data"],
                      headers={"Content-Type": "image/png"}).status_code == 403
    response = client.put("/api/flac/cover", content=thumbnails["data"], headers=png)
    assert response.status_code == 201, response.text
    cover = response.json()["cover_id"]
    assert client.get(f"/api/flac/cover/{cover}").content.startswith(b"\xff\xd8\xff")
    assert client.get("/api/flac/cover/" + "0" * 32).status_code == 404
    assert one(client, "a.wav", cover_id=cover)["status"] == "done"
    assert FLAC(local_dir / "a.flac").pictures[0].type == 3


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk"),
    ("https://youtu.be/abcdefghijk?t=1", "abcdefghijk"),
    ("https://youtube.com/shorts/abcdefghijk", "abcdefghijk"),
    ("https://evil.com/watch?v=abcdefghijk", None),
    ("https://www.youtube.com/watch?v=abcdefghijklm", None),
    (None, None),
])
def test_id_de_video(url, expected):
    assert flac.video_id(url) == expected


def test_miniatura_no_acepta_otra_cosa_que_un_id():
    with pytest.raises(safety.SafetyError):
        downloads.fetch_thumbnail("../../etc/pw")


def test_miniatura_con_netguard(monkeypatch):
    """La descarga pasa por el filtro de red: una IP privada se corta al conectar."""
    import socket

    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(OSError, match="bloqueada"):
        downloads.fetch_thumbnail("abcdefghijk")

"""Archivos: todo junto, y lo exportado va a la carpeta de música.

Se usan las funciones reales de producción (ffmpeg, HTTP, sistema de archivos). Solo se simulan
fallos del sistema operativo (EXDEV, enlaces no admitidos, disco lleno) parcheando ``os``/``shutil``.
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import archivos, exports, local, musicout, safety
from app.db import SCHEMA, SCHEMA_VERSION, Database
from app.media import Cancelled
from app.main import create_app

from conftest import requires_ffmpeg, run_ffmpeg, wait_job
from test_exports import _add_track, _tags

HIDDEN_TEMP = re.compile(r"^\.mdtime-[0-9a-f]{32}\.exp$")
POSIX = pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="permisos POSIX, sin root")


def _puede_crear_enlaces() -> bool:
    """En Windows los enlaces simbólicos exigen modo desarrollador o administrador."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            os.symlink(os.path.join(folder, "destino"), os.path.join(folder, "enlace"), target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
    return True


SYMLINKS = pytest.mark.skipif(not _puede_crear_enlaces(), reason="sin permiso para crear enlaces simbólicos")


def _tone(path: Path, seconds: float = 2.0, *extra: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", *extra, "-y", str(path))
    return path


def _ctx(client: TestClient):
    return client.app.state.ctx


def _music(client: TestClient) -> Path:
    return _ctx(client).local.root


def _tree(folder: Path) -> list[str]:
    """Todo lo que hay, también lo oculto: no debe quedar ningún temporal."""
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def _track(client: TestClient, tmp_path: Path, name: str = "t.wav", **fields) -> str:
    return _add_track(client, "audio", _tone(tmp_path / name), 2.0, **fields)


def _export(client: TestClient, track_id: str, fmt: str = "mp3", **entry) -> dict:
    body = {"tracks": [{"track_id": track_id, **entry}], "formats": [fmt]}
    response = client.post("/api/exports", json=body)
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"], timeout=60)


def _all_files(client: TestClient) -> list[dict]:
    response = client.get("/api/files")
    assert response.status_code == 200, response.text
    return response.json()["files"]


def _files(client: TestClient) -> list[dict]:
    """Lo que ve la interfaz en la vista normal: una descarga ya exportada no sale."""
    return [f for f in _all_files(client) if not f.get("exported")]


def _names(client: TestClient) -> list[str]:
    return sorted(f["name"] for f in _files(client))


# ---------------------------------------------------------------------------
# Exportar guarda en la carpeta de música (de extremo a extremo, por HTTP)
# ---------------------------------------------------------------------------

@requires_ffmpeg
def test_exportar_va_a_la_carpeta_de_musica_con_nombre_y_metadatos(client, tmp_path):
    track_id = _track(client, tmp_path, genres='["chiptune"]')
    job = _export(client, track_id, "mp3", file_name="Mi canción", metadata={"title": "Mi canción"})
    assert job["status"] == "done" and job["failed"] == 0, job["items"]
    item = job["items"][0]
    assert item["output_name"] == "Mi canción.mp3"
    result = _music(client) / "Mi canción.mp3"
    assert result.is_file()
    assert _tags(result)["genre"] == "Chiptune" and _tags(result)["title"] == "Mi canción"
    assert not list((_ctx(client).data_dir / "exportados").rglob("*.*"))
    assert _tree(_music(client)) == ["Mi canción.mp3"]  # sin temporales
    assert not list((_ctx(client).data_dir / "tmp").iterdir())


@requires_ffmpeg
def test_nunca_reemplaza_un_archivo(client, tmp_path):
    track_id = _track(client, tmp_path)
    mine = _music(client) / "Canal - Uno.mp3"
    mine.write_bytes(b"mi archivo")
    names = [_export(client, track_id, "mp3")["items"][0]["output_name"] for _ in range(3)]
    assert names == ["Canal - Uno (2).mp3", "Canal - Uno (3).mp3", "Canal - Uno (4).mp3"]
    assert mine.read_bytes() == b"mi archivo"


@requires_ffmpeg
def test_otro_programa_crea_el_mismo_nombre_a_la_vez(client, tmp_path, monkeypatch):
    track_id = _track(client, tmp_path)
    real = os.link
    calls = []

    def racing(src, dst, *args, **kwargs):
        if not calls:  # justo antes de publicar aparece un archivo ajeno con ese nombre
            calls.append(dst)
            Path(dst).write_bytes(b"ajeno")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "link", racing)
    job = _export(client, track_id, "mp3", file_name="Carrera")
    assert job["items"][0]["output_name"] == "Carrera (2).mp3"
    assert (_music(client) / "Carrera.mp3").read_bytes() == b"ajeno"
    assert _tree(_music(client)) == ["Carrera (2).mp3", "Carrera.mp3"]


@requires_ffmpeg
def test_exdev_simulado_no_importa_porque_nunca_se_renombra_entre_sistemas(client, tmp_path, monkeypatch):
    track_id = _track(client, tmp_path)
    tmp_root = str(_ctx(client).data_dir / "tmp")
    real_replace, real_rename, real_link = os.replace, os.rename, os.link

    def guard(real):
        def inner(src, dst, *args, **kwargs):
            if str(src).startswith(tmp_root):
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return real(src, dst, *args, **kwargs)
        return inner

    for name, real in (("replace", real_replace), ("rename", real_rename), ("link", real_link)):
        monkeypatch.setattr(os, name, guard(real))
    job = _export(client, track_id, "mp3", file_name="Entre montajes")
    assert job["status"] == "done", job["items"]
    assert _tree(_music(client)) == ["Entre montajes.mp3"]


@requires_ffmpeg
@pytest.mark.skipif(not Path("/dev/shm").is_dir(), reason="no hay /dev/shm")
def test_exportar_a_otro_sistema_de_archivos_real(client, tmp_path):
    shm = Path("/dev/shm") / f"mdtime-prueba-{os.getpid()}"
    shm.mkdir()
    try:
        if shm.stat().st_dev == (_ctx(client).data_dir).stat().st_dev:
            pytest.skip("/dev/shm comparte sistema de archivos con la carpeta de datos")
        _ctx(client).local.root = shm
        track_id = _track(client, tmp_path)
        with pytest.raises(OSError) as raised:  # prueba de que renombrar a mano sí fallaría
            os.rename(_ctx(client).data_dir, shm / "x")
        assert raised.value.errno in (errno.EXDEV, errno.ENOTEMPTY, errno.EBUSY, errno.EINVAL)
        job = _export(client, track_id, "mp3", file_name="Otro disco")
        assert job["status"] == "done", job["items"]
        assert (shm / "Otro disco.mp3").stat().st_size > 0
        assert _tree(shm) == ["Otro disco.mp3"]
    finally:
        shutil.rmtree(shm, ignore_errors=True)


@requires_ffmpeg
@pytest.mark.parametrize("renameat", [True, False])
def test_enlaces_duros_no_admitidos_tiene_alternativa_segura(client, tmp_path, monkeypatch, renameat):
    track_id = _track(client, tmp_path)

    def no_links(*args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "link", no_links)
    if not renameat:  # tampoco hay renameat2: queda la reserva con O_EXCL
        monkeypatch.setattr(musicout, "_renameat2_noreplace", lambda *a: False)
    (_music(client) / "Sin enlaces.mp3").write_bytes(b"ya estaba")
    job = _export(client, track_id, "mp3", file_name="Sin enlaces")
    assert job["items"][0]["output_name"] == "Sin enlaces (2).mp3"
    assert (_music(client) / "Sin enlaces.mp3").read_bytes() == b"ya estaba"
    assert _tree(_music(client)) == ["Sin enlaces (2).mp3", "Sin enlaces.mp3"]
    assert (_music(client) / "Sin enlaces (2).mp3").stat().st_size > 100


@requires_ffmpeg
def test_chmod_no_admitido_no_rompe(client, tmp_path, monkeypatch):
    track_id = _track(client, tmp_path)

    def no_chmod(*args, **kwargs):
        raise OSError(errno.EPERM, "no")

    monkeypatch.setattr(os, "chmod", no_chmod)
    assert _export(client, track_id, "mp3", file_name="Sin permisos")["status"] == "done"


@requires_ffmpeg
def test_disco_lleno_no_deja_nada_a_medias_y_avisa(client, tmp_path, monkeypatch):
    track_id = _track(client, tmp_path)
    real = shutil.copyfileobj

    def full(src, dst, *args, **kwargs):
        dst.write(b"mitad")
        dst.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "copyfileobj", full)
    job = _export(client, track_id, "mp3", file_name="Lleno")
    assert job["status"] == "failed"
    item = job["items"][0]
    assert item["status"] == "failed" and "espacio" in item["error"].lower()
    assert _tree(_music(client)) == []
    monkeypatch.setattr(shutil, "copyfileobj", real)
    # Reintentar tras liberar espacio funciona y no deja duplicados.
    retry = client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert retry.status_code == 202, retry.text
    done = wait_job(client, retry.json()["job_id"], timeout=60)
    assert done["status"] == "done"
    assert _tree(_music(client)) == ["Lleno.mp3"]


def test_cancelar_no_deja_ni_final_ni_temporal(tmp_path):
    import threading

    source = tmp_path / "salida.mp3"
    source.write_bytes(b"x" * 1000)
    music = tmp_path / "musica"
    music.mkdir()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        musicout.publish(music, source, "Cancelada", "mp3", (), cancel)
    assert _tree(music) == []


def test_fallo_al_publicar_borra_el_temporal(tmp_path, monkeypatch):
    source = tmp_path / "salida.mp3"
    source.write_bytes(b"x" * 1000)
    music = tmp_path / "musica"
    music.mkdir()

    def boom(*args, **kwargs):
        raise OSError(errno.EIO, "fallo de disco")

    monkeypatch.setattr(os, "link", boom)
    monkeypatch.setattr(musicout, "_renameat2_noreplace", boom)
    if os.name == "nt":  # en Windows la publicación sin enlaces es os.rename
        monkeypatch.setattr(os, "rename", boom)
    with pytest.raises(OSError):
        musicout.publish(music, source, "Fallo", "mp3", ())
    assert _tree(music) == []


# ---------------------------------------------------------------------------
# Carpeta ausente o sin escritura, y seguridad
# ---------------------------------------------------------------------------

@requires_ffmpeg
def test_sin_carpeta_de_musica_error_claro_y_no_guarda_en_otro_sitio(client, tmp_path):
    track_id = _track(client, tmp_path)
    missing = tmp_path / "no-existe"
    _ctx(client).local.root = missing
    job = _export(client, track_id, "mp3")
    item = job["items"][0]
    assert job["status"] == "failed" and item["status"] == "failed"
    assert item["error_kind"] == "music_folder"
    assert "Ajustes" in item["error"] and str(tmp_path) not in item["error"]
    assert not missing.exists()
    assert not list((_ctx(client).data_dir / "exportados").rglob("*.*"))
    assert not list(tmp_path.glob("*.mp3"))


@requires_ffmpeg
@POSIX
def test_carpeta_de_musica_sin_permiso_de_escritura(client, tmp_path):
    track_id = _track(client, tmp_path)
    music = _music(client)
    music.chmod(0o500)
    try:
        job = _export(client, track_id, "mp3")
    finally:
        music.chmod(0o700)
    item = job["items"][0]
    assert item["status"] == "failed" and item["error_kind"] == "music_folder"
    assert "Ajustes" in item["error"]
    assert _tree(music) == []


@requires_ffmpeg
def test_carpeta_de_musica_sin_permiso_simulado(client, tmp_path, monkeypatch):
    """Lo mismo en todos los sistemas: el sondeo de escritura de la música falla con PermissionError."""
    track_id = _track(client, tmp_path)
    music = _music(client).resolve()
    real_open = os.open

    def denied(path, flags, *args, **kwargs):
        if flags & os.O_CREAT and Path(os.fspath(path)).parent == music:
            raise PermissionError(errno.EACCES, "Permission denied", os.fspath(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", denied)
    job = _export(client, track_id, "mp3")
    item = job["items"][0]
    assert item["status"] == "failed" and item["error_kind"] == "music_folder"
    assert "Ajustes" in item["error"]
    assert _tree(music) == []


@requires_ffmpeg
def test_nombre_malicioso_no_sale_de_la_carpeta(client, tmp_path):
    track_id = _track(client, tmp_path)
    job = _export(client, track_id, "mp3", file_name="../../evil/..\\x:y*z")
    name = job["items"][0]["output_name"]
    assert "/" not in name and "\\" not in name and not name.startswith(".")  # ni oculto ni ruta
    assert [p.parent for p in _music(client).rglob("*.mp3")] == [_music(client)]
    assert not (tmp_path / "evil").exists()


@requires_ffmpeg
@SYMLINKS
def test_subcarpeta_convertida_en_enlace_no_se_sigue(client, local_dir, tmp_path):
    _tone(local_dir / "Sub" / "a.wav")
    ident = next(f["id"] for f in client.get("/api/local").json()["files"])
    outside = tmp_path / "fuera"
    outside.mkdir()
    shutil.rmtree(local_dir / "Sub")
    (local_dir / "Sub").symlink_to(outside, target_is_directory=True)
    response = client.post("/api/local/exports", json={"files": [ident], "format": "mp3"})
    assert response.status_code == 202
    job = wait_job(client, response.json()["job_id"], timeout=60)
    assert job["items"][0]["status"] == "failed"
    assert list(outside.iterdir()) == []


@requires_ffmpeg
def test_copia_de_volumen_va_a_la_misma_subcarpeta(client, local_dir):
    _tone(local_dir / "Discos" / "Uno" / "bajo.wav")
    _tone(local_dir / "raiz.wav")
    files = {f["name"]: f["id"] for f in client.get("/api/local").json()["files"]}
    response = client.post("/api/local/exports", json={"files": list(files.values()), "format": "keep"})
    job = wait_job(client, response.json()["job_id"], timeout=60)
    assert sorted(i["output_name"] for i in job["items"]) == ["Discos/Uno/bajo (2).wav", "raiz (2).wav"]
    assert _tree(local_dir) == [
        "Discos/Uno/bajo (2).wav", "Discos/Uno/bajo.wav", "raiz (2).wav", "raiz.wav",
    ]
    assert not list((_ctx(client).data_dir / "exportados").rglob("*.*"))


# ---------------------------------------------------------------------------
# Limpieza al arrancar
# ---------------------------------------------------------------------------

@SYMLINKS
def test_al_arrancar_solo_se_limpian_los_temporales_propios(client, local_dir, tmp_path):
    own = ".mdtime-" + "a" * 32 + ".exp"
    (local_dir / own).write_bytes(b"x")
    (local_dir / "Sub").mkdir()
    (local_dir / "Sub" / own).write_bytes(b"x")
    foreign = [".mdtime-" + "b" * 32 + ".part", ".mdtime-corto.exp", ".oculto.mp3", "canción.mp3"]
    for name in foreign:
        (local_dir / name).write_bytes(b"x")
    outside = tmp_path / "fuera"
    outside.mkdir()
    (outside / own).write_bytes(b"x")
    (local_dir / "enlace").symlink_to(outside, target_is_directory=True)

    _ctx(client).startup()

    assert not (local_dir / own).exists() and not (local_dir / "Sub" / own).exists()
    assert all((local_dir / name).exists() for name in foreign)
    assert (outside / own).exists()  # no se siguen enlaces


# ---------------------------------------------------------------------------
# Último recurso de publicación (reserva con O_EXCL): recuperable tras un apagado
# ---------------------------------------------------------------------------

MARKER = ".mdtime-" + "c" * 32 + ".res"
FINAL = "Canción 日本.mp3"

# Publica en otro proceso y lo mata sin limpieza (ni except ni finally) en el paso pedido.
CRASH = """
import os, sys
from pathlib import Path
from app import musicout

step, temp, final = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
real_marker, real_replace = musicout._write_marker, os.replace

def marker(*args):
    real_marker(*args)
    os._exit(9)

def replace(src, dst):
    if step == "reemplazo":
        real_replace(src, dst)
    os._exit(9)

if step == "marcador":
    musicout._write_marker = marker
else:
    os.replace = replace
musicout._publish_reserving(temp, final)
"""


def _staged(tmp_path: Path) -> tuple[Path, Path]:
    music = (tmp_path / "musica").resolve()
    music.mkdir()
    temp = music / (".mdtime-" + "d" * 32 + ".exp")
    temp.write_bytes(b"audio")
    return music, temp


@pytest.mark.parametrize("step", ["marcador", "reserva", "reemplazo"])
def test_apagado_en_cada_paso_de_la_reserva_se_recupera_al_arrancar(tmp_path, step):
    music, temp = _staged(tmp_path)
    final = music / FINAL
    child = subprocess.run(
        [sys.executable, "-c", CRASH, step, str(temp), str(final)],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=60,
    )
    assert child.returncode == 9, child.stderr
    assert len(list(music.glob(".mdtime-*.res"))) == 1
    assert final.exists() == (step != "marcador")

    musicout.clean_stale(music)

    assert _tree(music) == ([FINAL] if step == "reemplazo" else [])
    if step == "reemplazo":
        assert final.read_bytes() == b"audio"


def test_la_reserva_publica_y_no_deja_marcador(tmp_path):
    music, temp = _staged(tmp_path)
    musicout._publish_reserving(temp, music / FINAL)
    assert _tree(music) == [FINAL] and (music / FINAL).read_bytes() == b"audio"


def test_si_el_reemplazo_falla_no_quedan_reserva_ni_marcador(tmp_path, monkeypatch):
    music, temp = _staged(tmp_path)

    def boom(*args):
        raise OSError(errno.EIO, "fallo de disco")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        musicout._publish_reserving(temp, music / FINAL)
    assert _tree(music) == [temp.name]


def test_nombre_ocupado_en_el_ultimo_momento_no_deja_marcador_apuntandolo(tmp_path, monkeypatch):
    music, temp = _staged(tmp_path)
    real = musicout._write_marker
    seen = []

    def racing(marker, name):
        seen.append(sorted(p.name for p in music.glob("*.res")))  # nunca hay un marcador anterior
        real(marker, name)
        if name == "Carrera.mp3":
            (music / name).write_bytes(b"")  # ajeno y vacío: el caso más delicado

    def no_links(*args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(musicout, "_write_marker", racing)
    monkeypatch.setattr(os, "link", no_links)
    monkeypatch.setattr(musicout, "_renameat2_noreplace", lambda *a: False)
    monkeypatch.setattr(musicout, "_publish_no_replace", musicout._publish_reserving)  # también en Windows
    assert musicout.place(temp, music, "Carrera", "mp3") == "Carrera (2).mp3"
    assert seen == [[], []]
    musicout.clean_stale(music)
    assert _tree(music) == ["Carrera (2).mp3", "Carrera.mp3"]


@pytest.mark.parametrize("code, error", [(errno.EIO, safety.SafetyError), (errno.ENOSPC, musicout.NoSpaceError)])
def test_sin_poder_escribir_el_marcador_falla_claro_y_no_reserva(tmp_path, monkeypatch, code, error):
    music, temp = _staged(tmp_path)

    def boom(*args):
        raise OSError(code, "fallo de disco")

    monkeypatch.setattr(os, "fsync", boom)
    monkeypatch.setattr(musicout, "_publish_no_replace", musicout._publish_reserving)
    with pytest.raises(error):
        musicout.place(temp, music, "Sin marcador", "mp3")
    assert _tree(music) == [temp.name]


@pytest.mark.parametrize("content", [
    b"", b"\xff\xfe\x00basura", b"x" * 200_000, b"../fuera.mp3", b"Sub/dentro.mp3", b"Sub\\dentro.mp3",
    b".", b"..", b".oculto.mp3", b"vacio.mp3\x00", b"vacio.mp3\n",
])
def test_un_marcador_que_no_vale_solo_se_borra_a_si_mismo(tmp_path, content):
    music = tmp_path / "musica"
    (music / "Sub").mkdir(parents=True)
    victims = [tmp_path / "fuera.mp3", music / "Sub" / "dentro.mp3", music / ".oculto.mp3", music / "vacio.mp3"]
    for victim in victims:
        victim.write_bytes(b"")
    (music / MARKER).write_bytes(content)
    musicout.clean_stale(music)
    assert not (music / MARKER).exists()
    assert all(victim.exists() for victim in victims)


def test_el_marcador_solo_borra_un_archivo_normal_vacio_de_su_carpeta(tmp_path):
    music = tmp_path / "musica"
    (music / "Sub" / "carpeta.mp3").mkdir(parents=True)
    (music / "lleno.mp3").write_bytes(b"x")
    (music / "vacio.mp3").write_bytes(b"")  # el marcador está en Sub: este no es suyo
    for index, name in enumerate(["lleno.mp3", "vacio.mp3", "carpeta.mp3", "no-existe.mp3"]):
        (music / "Sub" / f".mdtime-{index:032x}.res").write_text(name, encoding="utf-8")
    musicout.clean_stale(music)
    assert _tree(music) == ["lleno.mp3", "vacio.mp3"]
    assert (music / "Sub" / "carpeta.mp3").is_dir()


@SYMLINKS
def test_el_marcador_no_borra_enlaces(tmp_path):
    music = tmp_path / "musica"
    music.mkdir()
    outside = tmp_path / "fuera.mp3"
    outside.write_bytes(b"")
    (music / "enlace.mp3").symlink_to(outside)
    (music / MARKER).write_bytes(b"enlace.mp3")
    musicout.clean_stale(music)
    assert (music / "enlace.mp3").is_symlink() and outside.exists()
    assert not (music / MARKER).exists()


def test_los_marcadores_no_salen_en_la_lista(client):
    (_music(client) / MARKER).write_bytes(b"algo.mp3")
    assert _files(client) == []


# ---------------------------------------------------------------------------
# Registro, repetidos y listado unificado
# ---------------------------------------------------------------------------

@requires_ffmpeg
def test_listado_unido_y_sin_repetidos(client, tmp_path):
    track_id = _track(client, tmp_path)
    (_music(client) / "Mía.mp3").write_bytes(b"x")
    files = {f["name"]: f for f in _files(client)}
    assert files["Mía.mp3"]["source"] == "local"
    download = next(f for f in files.values() if f["source"] == "download")
    assert download["id"] == track_id and download["kind"] == "audio"

    job = _export(client, track_id, "mp3", file_name="Exportada")
    assert job["status"] == "done"
    listed = _files(client)
    assert sorted(f["name"] for f in listed) == ["Exportada.mp3", "Mía.mp3"]
    assert all(f["source"] == "local" for f in listed)
    assert client.get(f"/api/tracks/{track_id}").status_code == 200  # sigue en Biblioteca

    # Limpiar la Cola no rompe el registro.
    assert client.post("/api/jobs/hide-finished", json={}).status_code == 200
    assert sorted(f["name"] for f in _files(client)) == ["Exportada.mp3", "Mía.mp3"]

    # Borrada la exportada, la descarga vuelve a salir.
    (_music(client) / "Exportada.mp3").unlink()
    again = _files(client)
    assert [f["source"] for f in again if f["id"] == track_id] == ["download"]


@requires_ffmpeg
def test_exportada_renombrada_o_convertida_sigue_ocultando_la_descarga(client, tmp_path):
    track_id = _track(client, tmp_path, "t.wav")
    other = _track(client, tmp_path, "u.wav")
    _export(client, track_id, "wav", file_name="Vieja")
    _export(client, other, "wav", file_name="Otra")
    assert [f["source"] for f in _files(client)] == ["local", "local"]

    # Renombrar desde la app.
    analyzed = client.post("/api/names/analyze", json={}).json()["files"]
    vieja = next(f for f in analyzed if f["name"] == "Vieja")
    result = client.post("/api/names/apply", json={"files": [{"id": vieja["id"], "name": "Nueva"}]}).json()
    assert result["results"][0]["status"] == "renamed"
    assert sorted(_names(client)) == ["Nueva.wav", "Otra.wav"]
    assert {f["source"] for f in _files(client)} == {"local"}
    # Deshacer también sigue el rastro.
    client.post("/api/names/undo", json={})
    assert sorted(_names(client)) == ["Otra.wav", "Vieja.wav"]
    assert {f["source"] for f in _files(client)} == {"local"}

    # Convertir a FLAC desde la app.
    listing = client.get("/api/flac/files").json()["files"]
    wav = next(f for f in listing if f["name"] == "Vieja.wav")
    response = client.post("/api/flac/jobs", json={"files": [{"id": wav["id"]}]})
    assert response.status_code == 202, response.text
    done = wait_job(client, response.json()["job_id"], timeout=60)
    assert done["status"] == "done", done["items"]
    assert sorted(_names(client)) == ["Otra.wav", "Vieja.flac"]
    assert {f["source"] for f in _files(client)} == {"local"}


@requires_ffmpeg
def test_borrar_la_pista_deja_la_exportada_como_musica_propia(client, tmp_path):
    track_id = _track(client, tmp_path)
    _export(client, track_id, "mp3", file_name="Se queda")
    assert client.delete(f"/api/tracks/{track_id}").status_code == 204
    listed = _files(client)
    assert [(f["name"], f["source"]) for f in listed] == [("Se queda.mp3", "local")]
    assert _ctx(client).db.conn.execute("SELECT COUNT(*) FROM music_exports").fetchone()[0] == 0


@requires_ffmpeg
def test_un_nombre_liberado_y_reutilizado_no_oculta_la_pista_equivocada(client, tmp_path):
    a = _track(client, tmp_path, "a.wav")
    b = _track(client, tmp_path, "b.wav", title="Dos")
    _export(client, a, "mp3", file_name="Mismo")
    (_music(client) / "Mismo.mp3").unlink()
    _export(client, b, "mp3", file_name="Mismo")
    sources = {f["id"]: f["source"] for f in _files(client) if f["source"] == "download"}
    assert a in sources and b not in sources


@requires_ffmpeg
def test_varias_exportaciones_de_la_misma_descarga_salen_todas(client, tmp_path):
    track_id = _track(client, tmp_path)
    _export(client, track_id, "mp3", file_name="Uno")
    _export(client, track_id, "wav", file_name="Uno")
    assert _names(client) == ["Uno.mp3", "Uno.wav"]
    (_music(client) / "Uno.mp3").unlink()
    assert _names(client) == ["Uno.wav"]  # queda una: la descarga sigue oculta


@requires_ffmpeg
@pytest.mark.parametrize("layout", ["dentro", "misma"])
def test_biblioteca_dentro_o_igual_a_la_carpeta_de_musica_no_se_lista_dos_veces(tmp_path, layout):
    music = tmp_path / "Música"
    data = music / "MD-Time" if layout == "dentro" else music
    music.mkdir()
    app = create_app(dist_dir=None, data_dir=data, local_dir=music)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        track_id = _track(client, tmp_path)
        (music / "propia.mp3").write_bytes(b"x")
        listed = _files(client)
        assert sorted((f["id"], f["source"]) for f in listed if f["source"] == "download") == [(track_id, "download")]
        assert [f["name"] for f in listed if f["source"] == "local"] == ["propia.mp3"]
        assert _export(client, track_id, "mp3", file_name="Fuera")["status"] == "done"
        listed = _files(client)
        assert sorted(f["name"] for f in listed) == ["Fuera.mp3", "propia.mp3"]
        assert not any("biblioteca" in f["folder"] for f in listed)


@requires_ffmpeg
def test_acciones_sobre_descargas_con_los_endpoints_de_pistas(client, tmp_path):
    track_id = _track(client, tmp_path)
    media = client.get(f"/api/tracks/{track_id}/media")
    assert media.status_code == 200 and media.content
    peaks = client.get(f"/api/tracks/{track_id}/peaks").json()
    assert peaks["duration"] == pytest.approx(2, abs=0.1) and peaks["peaks"]
    measured = client.post(f"/api/tracks/{track_id}/loudness", json={})
    assert measured.status_code == 200, measured.text
    assert measured.json()["lufs"] == pytest.approx(-21, abs=3)
    assert client.post("/api/tracks/zzz/loudness", json={}).status_code in (404, 422)
    assert client.post(f"/api/tracks/{'0' * 32}/loudness", json={}).status_code == 404


@requires_ffmpeg
def test_exportar_con_volumen_una_descarga_guarda_en_la_musica(client, tmp_path):
    track_id = _track(client, tmp_path)
    body = {"tracks": [{"track_id": track_id}], "formats": ["wav"],
            "loudness": {"enabled": True, "mode": "manual", "gain_db": -6}}
    response = client.post("/api/exports", json=body)
    job = wait_job(client, response.json()["job_id"], timeout=60)
    assert job["status"] == "done"
    assert (_music(client) / job["items"][0]["output_name"]).is_file()


@requires_ffmpeg
def test_reintentar_tras_arreglar_la_carpeta_no_duplica(client, tmp_path):
    track_id = _track(client, tmp_path)
    real = _music(client)
    _ctx(client).local.root = tmp_path / "todavia-no"
    job = _export(client, track_id, "mp3", file_name="Reintento")
    assert job["status"] == "failed"
    _ctx(client).local.root = real
    retry = client.post(f"/api/jobs/{job['id']}/retry", json={})
    done = wait_job(client, retry.json()["job_id"], timeout=60)
    assert done["status"] == "done"
    assert client.post(f"/api/jobs/{job['id']}/retry", json={}).status_code in (409, 422)  # ya reintentado
    assert _tree(real) == ["Reintento.mp3"]


@requires_ffmpeg
def test_lo_antiguo_de_exportados_no_se_mueve_y_mostrar_en_carpeta_sigue(client, tmp_path):
    ctx = _ctx(client)
    old = ctx.data_dir / "exportados" / "vieja.mp3"
    old.write_bytes(b"antigua")
    ctx.db.create_job(
        {"id": "old" * 8 + "ab", "type": "export", "status": "done", "params": "{}",
         "created_at": "2026-01-01T00:00:00Z"},
        [{"position": 1, "label": "vieja", "status": "done", "format": "mp3"}],
    )
    item = ctx.db.list_items("old" * 8 + "ab")[0]
    ctx.db.update_item(item["id"], output_name="vieja.mp3")
    opened = []
    ctx.launcher = lambda path: opened.append(path) or True
    response = client.post("/api/locations/open", json={"kind": "export", "id": f"{'old' * 8 + 'ab'}:{item['id']}"})
    assert response.status_code == 200 and opened == [old.resolve()]

    track_id = _track(client, tmp_path)
    new = _export(client, track_id, "mp3", file_name="Nueva")
    assert old.read_bytes() == b"antigua"
    assert [p.name for p in (ctx.data_dir / "exportados").iterdir()] == ["vieja.mp3"]
    response = client.post(
        "/api/locations/open", json={"kind": "export", "id": f"{new['id']}:{new['items'][0]['id']}"}
    )
    assert response.status_code == 200 and opened[-1] == (_music(client) / "Nueva.mp3").resolve()


@requires_ffmpeg
def test_la_exportacion_renombrada_se_sigue_encontrando_desde_la_cola(client, tmp_path):
    track_id = _track(client, tmp_path)
    job = _export(client, track_id, "wav", file_name="Antes")
    analyzed = client.post("/api/names/analyze", json={}).json()["files"]
    antes = next(f for f in analyzed if f["name"] == "Antes")
    client.post("/api/names/apply", json={"files": [{"id": antes["id"], "name": "Despues"}]})
    opened = []
    _ctx(client).launcher = lambda path: opened.append(path) or True
    response = client.post(
        "/api/locations/open", json={"kind": "export", "id": f"{job['id']}:{job['items'][0]['id']}"}
    )
    assert response.status_code == 200 and opened == [(_music(client) / "Despues.wav").resolve()]


@requires_ffmpeg
def test_fusionar_y_flac_no_tocan_las_descargas(client, tmp_path):
    track_id = _track(client, tmp_path)
    (_music(client) / "propia.wav").write_bytes(b"x")
    assert [f["name"] for f in client.get("/api/flac/files").json()["files"]] == ["propia.wav"]
    assert [f["name"] for f in client.post("/api/names/analyze", json={}).json()["files"]] == ["propia"]
    assert client.get(f"/api/tracks/{track_id}").status_code == 200


# ---------------------------------------------------------------------------
# Migración v8 -> v9
# ---------------------------------------------------------------------------

def _v8_database(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("DROP TABLE music_exports")
    conn.execute("ALTER TABLE job_items DROP COLUMN output_in")
    conn.execute(
        "INSERT INTO tracks (id, source_url, extractor, source_id, kind, file_name, container,"
        " duration, title, has_cover, created_at)"
        " VALUES ('t1','u','e','s','audio','original.mp3','mp3',1.0,'Vieja',0,'t')"
    )
    conn.execute(
        "INSERT INTO jobs (id, type, status, params, created_at) VALUES ('j1','export','done','{}','t')"
    )
    conn.execute(
        "INSERT INTO job_items (job_id, position, label, track_id, format, status, output_name)"
        " VALUES ('j1',1,'Vieja','t1','mp3','done','Vieja.mp3')"
    )
    conn.execute("PRAGMA user_version = 8")
    conn.commit()
    conn.close()


def test_migracion_v8_a_v9_con_respaldo_y_exportaciones_antiguas(tmp_path):
    assert SCHEMA_VERSION == 10
    path = tmp_path / "musica.db"
    _v8_database(path)
    db = Database(path)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == 10
    backups = list(tmp_path.glob("musica.db.backup-*.sqlite"))
    assert len(backups) == 1
    old = sqlite3.connect(backups[0])
    assert old.execute("PRAGMA user_version").fetchone()[0] == 8
    assert not old.execute("SELECT 1 FROM sqlite_master WHERE name='music_exports'").fetchall()
    old.close()
    item = db.list_items("j1")[0]
    assert item["output_name"] == "Vieja.mp3" and item["output_in"] is None  # antigua: en exportados/
    assert db.get_track("t1")["title"] == "Vieja"
    assert db.conn.execute("SELECT COUNT(*) FROM music_exports").fetchone()[0] == 0
    db.close()
    Database(path).conn  # abrir otra vez no migra ni respalda de nuevo
    assert len(list(tmp_path.glob("musica.db.backup-*.sqlite"))) == 1


def test_una_base_mas_nueva_no_se_abre(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 11")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError):
        Database(path).conn


# ---------------------------------------------------------------------------
# Rapidez: pocas llamadas al sistema de archivos, en paralelo y sin recorridos repetidos
# ---------------------------------------------------------------------------

class _CountingEntry:
    """``os.DirEntry`` que anota cada ``stat`` (el original es de C y no se puede parchear)."""

    def __init__(self, entry, calls):
        self._entry, self._calls = entry, calls
        self.name, self.path = entry.name, entry.path

    def stat(self, *, follow_symlinks=True):
        self._calls.append(self.path)
        return self._entry.stat(follow_symlinks=follow_symlinks)

    def is_dir(self, **kwargs):
        return self._entry.is_dir(**kwargs)

    def is_file(self, **kwargs):
        return self._entry.is_file(**kwargs)

    def is_symlink(self):
        return self._entry.is_symlink()


def _count_calls(monkeypatch) -> tuple[list[str], list[str]]:
    stats: list[str] = []
    resolves: list[str] = []
    real_scandir, real_stat, real_lstat, real_resolve = os.scandir, os.stat, os.lstat, Path.resolve

    class Scan:
        def __init__(self, folder):
            self.iterator = real_scandir(folder)

        def __enter__(self):
            return (_CountingEntry(entry, stats) for entry in self.iterator)

        def __exit__(self, *args):
            self.iterator.close()

    def counted(real):
        def call(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)):
                stats.append(os.fspath(path))
            return real(path, *args, **kwargs)
        return call

    def resolve(self, *args, **kwargs):
        resolves.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", Scan)
    monkeypatch.setattr(os, "stat", counted(real_stat))
    monkeypatch.setattr(os, "lstat", counted(real_lstat))
    monkeypatch.setattr(Path, "resolve", resolve)
    return stats, resolves


def _fill(root: Path, names: list[str]) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(name.encode())


@SYMLINKS
def test_un_stat_por_archivo_y_ningun_resolve_por_archivo(tmp_path, monkeypatch):
    root = (tmp_path / "musica").resolve()
    names = [f"{folder}{index:02}.mp3" for folder in ("", "a/", "a/b/") for index in range(10)]
    _fill(root, names)
    outside = tmp_path / "fuera"
    _fill(outside, ["x.mp3"])
    (root / "enlace").symlink_to(outside, target_is_directory=True)
    (root / "enlace.mp3").symlink_to(outside / "x.mp3")
    library = local.LocalLibrary(root)
    stats, resolves = _count_calls(monkeypatch)
    listing = library.scan()
    monkeypatch.undo()
    found = [f"{f['folder']}/{f['name']}".lstrip("/") for f in listing["files"]]
    assert found == names  # mismo orden de siempre; los enlaces no salen
    media_calls = [path for path in stats if path.endswith(".mp3")]
    assert sorted(media_calls) == sorted(str(root / name) for name in names)
    assert sorted(resolves) == sorted([str(root), str(root / "a"), str(root / "a" / "b")])
    size = {f["name"]: f["size"] for f in listing["files"] if f["folder"] == ""}
    assert size["00.mp3"] == len(b"00.mp3")
    rel, length, mtime = library.stats[local.file_id("a/00.mp3")]
    assert (rel, length, mtime) == ("a/00.mp3", 8, (root / "a/00.mp3").stat().st_mtime_ns)


def test_los_limites_cortan_en_el_mismo_sitio(tmp_path, monkeypatch):
    _fill(tmp_path, ["a.mp3", "c.mp3", "b/1.mp3", "b/2.mp3"])
    monkeypatch.setattr(local, "MAX_FILES", 3)
    listing = local.LocalLibrary(tmp_path).scan()
    assert [f["name"] for f in listing["files"]] == ["a.mp3", "c.mp3", "1.mp3"]
    assert listing["truncated"]
    monkeypatch.setattr(local, "MAX_FILES", 4)
    assert not local.LocalLibrary(tmp_path).scan()["truncated"]


def test_los_stat_van_en_paralelo_y_acotados(client, tmp_path, monkeypatch):
    names = [f"{index:02}.mp3" for index in range(40)]
    _fill(_music(client), names)
    ctx = _ctx(client)
    for index in range(20):
        source = tmp_path / f"d{index}.wav"
        source.write_bytes(b"x")
        _add_track(client, "audio", source, 1.0, title=f"Descarga {index:02}")
    lock = threading.Lock()
    running: dict[str, int] = {}
    peak: dict[str, int] = {}
    real = os.stat

    def slow(path, *args, **kwargs):
        text = os.fspath(path) if isinstance(path, (str, os.PathLike)) else ""
        kind = "music" if text.endswith(".mp3") else "download" if text.endswith(".wav") else ""
        if not kind:
            return real(path, *args, **kwargs)
        with lock:
            running[kind] = running.get(kind, 0) + 1
            peak[kind] = max(peak.get(kind, 0), running[kind])
        time.sleep(0.01)
        try:
            return real(path, *args, **kwargs)
        finally:
            with lock:
                running[kind] -= 1

    expected = [track["id"] for track in ctx.db.list_tracks()]
    monkeypatch.setattr(os, "stat", slow)
    files = _files(client)
    assert 1 < peak["music"] <= local.STAT_THREADS
    assert 1 < peak["download"] <= local.STAT_THREADS
    assert [f["name"] for f in files[:40]] == names
    assert [f["id"] for f in files[40:]] == expected


def test_peticiones_a_la_vez_comparten_recorrido_sin_datos_viejos():
    state = ["viejo"]
    runs: list[str] = []
    started, release = threading.Event(), threading.Event()

    def slow():
        seen = state[0]
        runs.append(seen)
        started.set()
        assert release.wait(5)
        return seen

    shared = archivos.Coalescer(slow)
    results: list[str] = []
    first = threading.Thread(target=lambda: results.append(shared()))
    first.start()
    assert started.wait(5)
    state[0] = "nuevo"  # cambia con un recorrido ya en curso
    later = [threading.Thread(target=lambda: results.append(shared())) for _ in range(4)]
    for thread in later:
        thread.start()
    time.sleep(0.1)
    release.set()
    for thread in [first, *later]:
        thread.join(5)
    assert runs == ["viejo", "nuevo"]
    assert sorted(results) == ["nuevo"] * 4 + ["viejo"]
    assert shared() == "nuevo" and len(runs) == 3  # sin caché: cada petición suelta vuelve a mirar


def test_un_recorrido_que_falla_no_bloquea_el_siguiente():
    outcomes = iter([OSError("disco"), "bien"])

    def run():
        value = next(outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    shared = archivos.Coalescer(run)
    with pytest.raises(OSError):
        shared()
    assert shared() == "bien"


# ---------------------------------------------------------------------------
# Nombre por defecto: el título no se pierde por una lista de artistas larga
# ---------------------------------------------------------------------------

def _default(artist: str, title: str) -> str:
    return exports.default_base_name(None, {"artist": artist, "title": title})


def _fits(name: str) -> bool:
    return len(name) <= safety.MAX_FILE_NAME and len(name.encode()) <= safety.MAX_FILE_NAME_BYTES


def test_con_muchos_artistas_se_recorta_el_artista_en_una_coma():
    artists = ", ".join(f"Artista {index:02}" for index in range(30))
    name = _default(artists, "La canción")
    assert _fits(name) and name.endswith("Artista 07… - La canción"), name


def test_recorte_sin_comas_japones_y_emojis():
    for artist, title in (("a" * 300, "Título"), ("あ" * 100, "曲の名前"), ("🎵" * 100, "Éxito 🎉")):
        name = _default(artist, title)
        assert _fits(name) and name.startswith(artist[0]) and name.endswith(f"… - {title}"), name


def test_solo_si_el_titulo_no_cabe_se_corta_el():
    assert _default("Alguien", "t" * 300) == "t" * safety.MAX_FILE_NAME
    assert _default("Alguien", "t" * 119) == "t" * 119
    long_title = "曲" * 100
    assert _default("Alguien", long_title) == "曲" * 66


def test_lo_que_cabe_y_el_nombre_escrito_no_cambian():
    assert _default("A, B", "Uno") == "A, B - Uno"
    assert _default("", "Uno") == "Uno" and _default("A", "") == "sin titulo"
    typed = ", ".join(["Nombre"] * 40)
    assert exports.default_base_name(typed, {}) == safety.sanitize_file_name(typed)


# ---------------------------------------------------------------------------
# Lo publicado cuenta como hecho
# ---------------------------------------------------------------------------

@requires_ffmpeg
def test_borrar_la_pista_mientras_se_exporta_no_marca_error(client, tmp_path, monkeypatch):
    track_id = _track(client, tmp_path)
    real = musicout.publish

    def publish_then_delete(*args, **kwargs):
        name = real(*args, **kwargs)
        _ctx(client).db.delete_track(track_id)
        return name

    monkeypatch.setattr(musicout, "publish", publish_then_delete)
    job = _export(client, track_id, "mp3", file_name="Borrada")
    assert job["status"] == "done" and job["failed"] == 0, job["items"]
    assert job["items"][0]["status"] == "done"
    assert job["items"][0]["output_name"] == "Borrada.mp3"
    assert _tree(_music(client)) == ["Borrada.mp3"]


# ---------------------------------------------------------------------------
# Copias hechas por MD-Time (v10): el campo ``copy`` del listado
# ---------------------------------------------------------------------------

def _copy_flags(client: TestClient) -> dict[str, bool]:
    return {f["name"]: f["copy"] for f in _files(client)}


@requires_ffmpeg
def test_original_sin_rastro_no_es_copia(client, local_dir):
    _tone(local_dir / "propia.wav")
    assert _copy_flags(client) == {"propia.wav": False}


@requires_ffmpeg
def test_exportacion_de_una_descarga_es_copia_y_la_descarga_es_original(client, tmp_path):
    track_id = _track(client, tmp_path)
    assert [(f["copy"], f["exported"]) for f in _all_files(client)] == [(False, False)]  # la descarga
    _export(client, track_id, "mp3", file_name="Cancion")
    by_source = {f["source"]: f for f in _all_files(client)}
    assert by_source["local"]["copy"] is True and by_source["local"]["name"] == "Cancion.mp3"
    assert by_source["download"]["copy"] is False and by_source["download"]["exported"] is True
    assert _copy_flags(client) == {"Cancion.mp3": True}  # vista normal: sale solo la exportación


@requires_ffmpeg
def test_salida_local_con_numero_es_copia_y_el_original_no(client, local_dir):
    _tone(local_dir / "mi_musica" / "bajo.wav")
    ident = client.get("/api/local").json()["files"][0]["id"]
    response = client.post("/api/local/exports", json={"files": [ident], "format": "keep"})
    job = wait_job(client, response.json()["job_id"], timeout=60)
    assert job["items"][0]["output_name"] == "mi_musica/bajo (2).wav"
    assert _copy_flags(client) == {"bajo.wav": False, "bajo (2).wav": True}
    assert _ctx(client).db.copy_rels() == {"mi_musica/bajo (2).wav"}
    assert _tree(local_dir) == ["mi_musica/bajo (2).wav", "mi_musica/bajo.wav"]  # no se tocó nada


@requires_ffmpeg
def test_renombrar_una_copia_sigue_siendo_copia(client, local_dir):
    _tone(local_dir / "bajo.wav")
    ident = client.get("/api/local").json()["files"][0]["id"]
    wait_job(client, client.post("/api/local/exports", json={"files": [ident], "format": "keep"}).json()["job_id"], timeout=60)
    analyzed = client.post("/api/names/analyze", json={}).json()["files"]
    copia = next(f for f in analyzed if f["name"] == "bajo (2)")
    client.post("/api/names/apply", json={"files": [{"id": copia["id"], "name": "Nueva"}]})
    assert _copy_flags(client) == {"bajo.wav": False, "Nueva.wav": True}
    client.post("/api/names/undo", json={})
    assert _copy_flags(client) == {"bajo.wav": False, "bajo (2).wav": True}


def test_mover_el_rastro_de_una_copia_y_de_una_exportacion(tmp_path):
    db = Database(tmp_path / "musica.db")
    db.add_local_copy("a (2).mp3", 1)
    db.move_music_export("a (2).mp3", "b.mp3")
    assert db.copy_rels() == {"b.mp3"}
    db.move_music_export("sin rastro.mp3", "otro.mp3")  # no inventa nada
    assert db.copy_rels() == {"b.mp3"}
    db.close()


# ---------------------------------------------------------------------------
# Migración v9 -> v10
# ---------------------------------------------------------------------------

def test_migracion_v9_a_v10_rellena_las_copias_locales(tmp_path):
    path = tmp_path / "musica.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("DROP TABLE local_copies")
    ok = '{"local": true, "files": ["a.wav", "b.wav"]}'
    conn.execute("INSERT INTO jobs (id, type, status, params, created_at) VALUES ('l','export','done',?,'t')", (ok,))
    conn.execute("INSERT INTO jobs (id, type, status, params, created_at) VALUES ('f','export','done',?,'t')",
                 ('{"local": true, "flac": true, "files": []}',))
    conn.execute("INSERT INTO jobs (id, type, status, params, created_at) VALUES ('d','export','done','{}','t')")
    conn.execute("INSERT INTO jobs (id, type, status, params, created_at) VALUES ('x','export','done','no json','t')")
    rows = [("l", 1, "done", "musica", "a (2).wav"), ("l", 2, "failed", "musica", "b (2).wav"),
            ("f", 1, "done", "musica", "c.flac"), ("d", 1, "done", "musica", "d.mp3"),
            ("x", 1, "done", "musica", "x.mp3"), ("l", 3, "done", None, "vieja (2).wav"),
            ("l", 4, "done", "musica", "mi_musica\\bajo (2).wav")]
    for job, pos, status, where, name in rows:
        conn.execute(
            "INSERT INTO job_items (job_id, position, label, format, status, output_in, output_name)"
            " VALUES (?,?,?,?,?,?,?)", (job, pos, "x", "keep", status, where, name))
    conn.execute("PRAGMA user_version = 9")
    conn.commit()
    conn.close()
    db = Database(path)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == 10
    assert db.copy_rels() == {"a (2).wav", "mi_musica/bajo (2).wav"}  # (con \\ antigua en POSIX) solo salidas locales terminadas en la música
    assert len(list(tmp_path.glob("musica.db.backup-*.sqlite"))) == 1
    db.close()
    Database(path).conn  # abrir otra vez no repite ni duplica
    assert len(list(tmp_path.glob("musica.db.backup-*.sqlite"))) == 1


def test_rutas_con_barra_invertida_se_guardan_y_mueven_en_posix(tmp_path):
    db = Database(tmp_path / "musica.db")
    db.add_local_copy("mi_musica\\a (2).wav", 1)
    assert db.copy_rels() == {"mi_musica/a (2).wav"}
    db.move_music_export("mi_musica\\a (2).wav", "mi_musica\\b.wav")
    assert db.copy_rels() == {"mi_musica/b.wav"}
    db.close()

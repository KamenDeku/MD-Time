"""Latido de la biblioteca, con tiempos cortos inyectados."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadCancelled

from app import enuso
from app.main import create_app

FAST = {"intervalo": 0.05, "espera": 0.5, "pausa": 0.02}


def left(data: Path) -> list[str]:
    """Lo que hay, sin la carpeta de música de prueba que crea ``conftest``."""
    return [p.name for p in data.iterdir() if p.name != "musica-local"]


def lock(data: Path, tipo: str = "local", **extra) -> enuso.Latido:
    return enuso.Latido(data, tipo, **{**FAST, **extra})


def mark(data: Path) -> dict:
    return json.loads((data / enuso.NOMBRE).read_text(encoding="utf-8"))


def test_sin_marca_no_espera_nada_y_al_salir_no_queda_nada(tmp_path: Path):
    latido = enuso.Latido(tmp_path, "local")  # tiempos reales: no debe tocar ninguna espera
    started = time.monotonic()
    latido.acquire()
    assert time.monotonic() - started < 1
    assert mark(tmp_path) == {"id": latido.id, "tipo": "local", "latido": 1}
    latido.release()
    latido.release()
    assert left(tmp_path) == []


def test_los_tiempos_reales_son_los_del_contrato():
    assert (enuso.INTERVALO, enuso.ESPERA) == (10.0, 25.0)


def test_el_latido_cambia_el_contenido_sin_depender_del_reloj(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 0.0)  # un reloj parado o cambiado no importa
    latido = lock(tmp_path)
    latido.acquire()
    try:
        first = mark(tmp_path)["latido"]
        time.sleep(0.3)
        assert mark(tmp_path)["latido"] > first
        assert left(tmp_path) == [enuso.NOMBRE]
    finally:
        latido.release()


def test_con_otro_vivo_no_entra_y_dice_donde_esta(tmp_path: Path):
    owner = lock(tmp_path, "docker")
    owner.acquire()
    try:
        with pytest.raises(enuso.EnUso) as error:
            lock(tmp_path, "escritorio").acquire()
        assert "ya está abierto con esta biblioteca (en Docker)" in str(error.value)
        assert mark(tmp_path)["id"] == owner.id
    finally:
        owner.release()


@pytest.mark.parametrize("content", [
    json.dumps({"id": "muerto", "tipo": "docker", "latido": 7}).encode(), b"", b"{roto", b"\xff\xfe", b"[1]",
])
def test_una_marca_que_no_cambia_se_toma_tras_la_espera(tmp_path: Path, content: bytes, caplog):
    (tmp_path / enuso.NOMBRE).write_bytes(content)
    latido = lock(tmp_path)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        latido.acquire()
    try:
        assert 0.5 <= time.monotonic() - started < 3
        assert mark(tmp_path)["id"] == latido.id
        assert "espero hasta 0.5 s" in caplog.text and "se toma la biblioteca" in caplog.text
    finally:
        latido.release()
    assert left(tmp_path) == []


def test_si_el_otro_sale_mientras_se_espera_entra_enseguida(tmp_path: Path):
    (tmp_path / enuso.NOMBRE).write_text('{"id": "a", "latido": 1}', encoding="utf-8")
    timer = threading.Timer(0.2, (tmp_path / enuso.NOMBRE).unlink)
    timer.start()
    latido = lock(tmp_path, espera=10)
    started = time.monotonic()
    latido.acquire()
    timer.join()
    latido.release()
    assert time.monotonic() - started < 3


def test_disco_lento_una_lectura_que_tarda_mas_que_la_espera_no_oculta_al_vivo(tmp_path: Path, monkeypatch):
    path = tmp_path / enuso.NOMBRE
    path.write_text('{"id": "a", "latido": 1}', encoding="utf-8")
    latido = lock(tmp_path, espera=0.1)
    reads = []
    real = latido._leer

    def slow(*args):
        content = real(*args)
        reads.append(1)
        if len(reads) == 1:
            time.sleep(0.3)
            path.write_text('{"id": "a", "latido": 2}', encoding="utf-8")
        return content

    monkeypatch.setattr(latido, "_leer", slow)
    with pytest.raises(enuso.EnUso):
        latido.acquire()


def test_dos_arranques_a_la_vez_solo_entra_uno(tmp_path: Path):
    for round_, stale in enumerate((False, True, False, True)):
        data = tmp_path / str(round_)
        data.mkdir()
        if stale:
            (data / enuso.NOMBRE).write_text('{"id": "muerto", "latido": 1}', encoding="utf-8")
        results: list[str] = []
        latches = [lock(data, intervalo=0.1, espera=0.6) for _ in range(2)]
        barrier = threading.Barrier(2)

        def run(latido: enuso.Latido) -> None:
            barrier.wait()
            try:
                latido.acquire()
                results.append(latido.id)
            except enuso.EnUso:
                results.append("en uso")

        threads = [threading.Thread(target=run, args=(latido,)) for latido in latches]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        try:
            assert results.count("en uso") == 1, (stale, results)
            assert mark(data)["id"] in results
        finally:
            for latido in latches:
                latido.release()


def test_si_otro_la_sustituye_deja_de_escribir_y_avisa(tmp_path: Path):
    lost = threading.Event()
    latido = lock(tmp_path, on_lost=lost.set)
    latido.acquire()
    foreign = '{"id": "otro", "tipo": "docker", "latido": 3}'
    (tmp_path / enuso.NOMBRE).write_text(foreign, encoding="utf-8")
    assert lost.wait(2)
    time.sleep(0.2)
    latido.release()
    assert (tmp_path / enuso.NOMBRE).read_text(encoding="utf-8") == foreign


def test_si_borran_la_marca_vuelve_a_ponerla(tmp_path: Path):
    latido = lock(tmp_path)
    latido.acquire()
    try:
        (tmp_path / enuso.NOMBRE).unlink()
        time.sleep(0.3)
        assert mark(tmp_path)["id"] == latido.id
    finally:
        latido.release()


def test_carpeta_sin_escritura_da_oserror(tmp_path: Path):
    with pytest.raises(OSError):
        lock(tmp_path / "no-existe").acquire()


def test_tipo_segun_el_entorno(monkeypatch):
    monkeypatch.delenv("MUSICA_ESCRITORIO", raising=False)
    monkeypatch.setenv("MUSICA_DIR_ANFITRION", "C:/x")
    assert enuso.tipo_actual() == "docker"
    monkeypatch.setenv("MUSICA_ESCRITORIO", "1")
    assert enuso.tipo_actual() == "escritorio"


# -- suspensión del equipo, con relojes falsos --------------------------------


class Clocks:
    """Reloj monotónico, de pared y «sleep» falsos; ``al_dormir`` actúa en cada siesta."""

    def __init__(self) -> None:
        self.mono, self.wall, self.sleeps = 100.0, 1_000_000.0, 0
        self.al_dormir = lambda n: None

    def jump(self, seconds: float, *, mono: bool = True, wall: bool = True) -> None:
        self.mono += seconds if mono else 0
        self.wall += seconds if wall else 0

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.jump(seconds)
        self.al_dormir(self.sleeps)

    def kwargs(self) -> dict:
        return {"reloj": lambda: self.mono, "pared": lambda: self.wall, "dormir": self.sleep}


def real_times(data: Path, clocks: Clocks, **extra) -> enuso.Latido:
    return enuso.Latido(data, "local", **{**clocks.kwargs(), **extra})


def foreign(data: Path, beat: int = 1) -> bytes:
    content = json.dumps({"id": "otro", "tipo": "docker", "latido": beat}).encode()
    (data / enuso.NOMBRE).write_bytes(content)
    return content


@pytest.mark.parametrize("mono", [True, False])  # Windows cuenta lo dormido; Linux solo en la hora
def test_dormir_mientras_se_observa_no_da_por_muerto_a_un_vivo(tmp_path: Path, mono: bool):
    foreign(tmp_path)
    clocks = Clocks()

    def on_sleep(n: int) -> None:
        if n == 3:
            clocks.jump(3600, mono=mono)
        if n == 23:  # late 10 s de tiempo despierto después de despertar
            foreign(tmp_path, 2)

    clocks.al_dormir = on_sleep
    with pytest.raises(enuso.EnUso):
        real_times(tmp_path, clocks).acquire()


def test_dormir_mientras_se_observa_a_un_muerto_reinicia_la_espera_completa(tmp_path: Path):
    foreign(tmp_path)
    clocks = Clocks()
    woke = []

    def on_sleep(n: int) -> None:
        if n == 10:
            clocks.jump(3600)
            woke.append(clocks.mono)

    clocks.al_dormir = on_sleep
    latido = real_times(tmp_path, clocks)
    latido.acquire()
    try:
        assert clocks.mono - woke[0] == pytest.approx(enuso.ESPERA)
        assert mark(tmp_path)["id"] == latido.id
    finally:
        latido.release()


def test_un_cambio_de_hora_no_provoca_cierres(tmp_path: Path):
    clocks = Clocks()
    lost = []
    latido = real_times(tmp_path, clocks, on_lost=lambda: lost.append(1))
    latido.acquire()
    try:
        for hours in (1, -2, 24):
            clocks.jump(hours * 3600, mono=False)
            assert latido.vigente() and not latido.perdida()
        assert lost == [] and mark(tmp_path)["id"] == latido.id
    finally:
        latido.release()


def test_sin_salto_no_se_lee_el_disco(tmp_path: Path, monkeypatch):
    clocks = Clocks()
    latido = real_times(tmp_path, clocks)
    latido.acquire()
    monkeypatch.setattr(latido, "_leer", lambda *_: pytest.fail("leyó el disco"))
    clocks.jump(2 * enuso.INTERVALO)
    assert latido.vigente() and not latido.perdida()
    monkeypatch.undo()
    latido.release()


def test_si_al_despertar_la_marca_no_se_puede_leer_no_se_da_por_buena_ni_se_cierra(tmp_path: Path, monkeypatch):
    clocks = Clocks()
    latido = real_times(tmp_path, clocks)
    latido.acquire()
    clocks.jump(3600)
    monkeypatch.setattr(latido, "_leer", lambda *_: enuso._ILEGIBLE)
    assert not latido.vigente() and not latido.lost
    monkeypatch.undo()
    assert latido.vigente()
    latido.release()


def test_el_hilo_comprueba_enseguida_al_despertar(tmp_path: Path):
    clocks = Clocks()
    lost = threading.Event()
    latido = enuso.Latido(
        tmp_path, "local", intervalo=30, on_lost=lost.set, reloj=lambda: clocks.mono, pared=lambda: clocks.wall
    )
    latido.acquire()
    content = foreign(tmp_path)
    clocks.jump(3600, mono=False)
    assert lost.wait(3)  # mucho antes de los 30 s del intervalo
    latido.release()
    assert (tmp_path / enuso.NOMBRE).read_bytes() == content


def dump(path: Path) -> list[str]:
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


@pytest.mark.parametrize("despertar", ["peticion", "trabajo", "cierre"])
def test_dueno_que_despierta_con_marca_ajena_no_escribe_nada_y_sale_con_4(tmp_path: Path, despertar: str):
    data = tmp_path / "datos"
    app = create_app(data_dir=data, local_dir=tmp_path / "musica", dist_dir=tmp_path / "nada")
    ctx = app.state.ctx
    codes: list[int] = []
    ctx.request_exit = codes.append
    data.mkdir()
    clocks = Clocks()
    ctx.latido = enuso.Latido(data, "local", intervalo=3600, on_lost=ctx.library_lost, **clocks.kwargs())
    ctx.latido.acquire()
    database = data / "musica.db"
    with TestClient(app, base_url="http://127.0.0.1:8765") as api:
        jobs = ctx.jobs
        ctx.db.create_job(
            {"id": "j", "type": "download", "status": "running", "params": "{}", "created_at": "2026-01-01"}, []
        )
        before, rows = database.read_bytes(), dump(database)
        content = foreign(data)
        clocks.jump(8000)
        if despertar == "peticion":
            response = api.post("/api/jobs/j/cancel", json={}, headers={"Origin": "http://127.0.0.1:8765"})
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "library_in_use"
            assert codes == [4]
        elif despertar == "trabajo":
            with pytest.raises(sqlite3.OperationalError):
                ctx.db.update_job("j", status="cancelled")
            assert codes == [4] and jobs._stopping
    assert codes == [4]
    assert database.read_bytes() == before and dump(database) == rows  # ni volcado del WAL al cerrar
    assert (data / enuso.NOMBRE).read_bytes() == content


def test_un_trabajo_en_curso_para_al_perder_la_biblioteca(tmp_path: Path):
    data = tmp_path / "datos"
    started, cancelled = threading.Event(), threading.Event()

    def download(spec, report, cancel, find_existing):
        started.set()
        if cancel.wait(10):
            cancelled.set()
        raise DownloadCancelled()

    app = create_app(data_dir=data, local_dir=tmp_path / "musica", dist_dir=tmp_path / "nada", downloader=download)
    ctx = app.state.ctx
    codes: list[int] = []
    ctx.request_exit = codes.append
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        ctx.db.create_job(
            {"id": "j", "type": "download", "status": "queued", "params": "{}", "created_at": "2026-01-01"},
            [{"position": 1, "label": "x", "source_url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"}],
        )
        ctx.jobs.enqueue("j")
        assert started.wait(5)
        before = dump(data / "musica.db")
        foreign(data)
        ctx.latido.renovar()  # el latido lo nota
        assert cancelled.wait(5)
    assert codes == [4]
    assert dump(data / "musica.db") == before

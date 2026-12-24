"""Fase 6: música parecida con el Mix de YouTube (solo se muestra, nada se descarga).

Ninguna prueba toca YouTube: el lector del Mix es un doble, y ``read_mix`` se prueba
con un ``YoutubeDL`` falso.
"""

from __future__ import annotations

import contextlib
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadError

from app import downloads, identify, recommend
from app.cookies import Cookies
from app.db import Database
from app.jobs import DownloadResult
from app.local import LocalLibrary
from app.main import create_app
from app.safety import MediaInfo, SafetyError

from conftest import write_tiny_wav
from test_cookies import write_cookies


def vid(n: int) -> str:
    return f"vid{n:08d}"


def entry(n: int, title: str, channel: str = "Canal", duration: Any = 200, **extra: Any) -> dict:
    return {"id": vid(n), "title": title, "channel": channel, "duration": duration, **extra}


class Env:
    def __init__(self, client: TestClient, local: Path) -> None:
        self.client = client
        self.local = local
        self.mixes: dict[str, Any] = {}
        self.reads: list[str] = []
        self.downloads: list[str] = []
        self.gate: Optional[threading.Event] = None

    def reader(self, video_id: str) -> Any:
        self.reads.append(video_id)
        if self.gate is not None:
            self.gate.wait(5)
        value = self.mixes.get(video_id, [])
        if isinstance(value, BaseException):
            raise value
        return value

    @property
    def db(self) -> Database:
        return self.client.app.state.ctx.db

    def track(self, n: int, title: str, artist: Optional[str] = "Canal", **extra: Any) -> str:
        track_id = f"{n:032x}"
        self.db.create_track({
            "id": track_id, "source_url": f"https://www.youtube.com/watch?v={vid(n)}",
            "extractor": "youtube", "source_id": vid(n), "kind": "audio", "file_name": "original.wav",
            "container": "wav", "duration": 1.0, "title": title, "artist": artist,
            "has_cover": 0, "created_at": f"2026-01-{n % 28 + 1:02d}T00:00:00Z", **extra,
        })
        return track_id

    def local_file(self, name: str) -> None:
        (self.local / name).write_bytes(b"x")

    def start(self, scope: str = "track", ident: Optional[str] = None, **extra: Any):
        return self.client.post("/api/recommendations", json={"scope": scope, "id": ident, **extra})

    def wait(self, scope: str = "track", ident: Optional[str] = None, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            params = {"scope": scope, **({"id": ident} if ident else {})}
            state = self.client.get("/api/recommendations", params=params).json()
            if state["status"] != "running":
                return state
            time.sleep(0.01)
        raise AssertionError("la tanda no terminó")

    def run(self, scope: str = "track", ident: Optional[str] = None, **extra: Any) -> dict:
        response = self.start(scope, ident, **extra)
        assert response.status_code == 202, response.text
        return self.wait(scope, ident)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch) -> None:
    monkeypatch.setattr(recommend, "PAUSE", 0)


@pytest.fixture
def env(tmp_path: Path, local_dir: Path) -> Any:
    holder: dict[str, Env] = {}

    def downloader(spec, report, cancel, find_existing) -> DownloadResult:
        holder["env"].downloads.append(spec.url)
        path = write_tiny_wav(tmp_path / "datos" / "tmp" / spec.job_id / f"{spec.item_id}.wav")
        return DownloadResult(
            kind=spec.mode, extractor="youtube", source_id=spec.url.split("v=")[-1],
            source_url=spec.url, title=spec.title or "Canción", artist="Canal", album=None,
            media=MediaInfo(container="wav", vcodec=None, acodec="pcm_s16le", height=None,
                            duration=0.2, path=path),
        )

    def analyzer(url, playlist, find_existing, **kwargs):
        raise AssertionError("recomendar no analiza links")

    app = create_app(dist_dir=None, data_dir=tmp_path / "datos", analyzer=analyzer, downloader=downloader,
                     local_dir=local_dir, mix_reader=lambda video_id: holder["env"].reader(video_id))
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        holder["env"] = Env(client, local_dir)
        yield holder["env"]


def titles(state: dict) -> list[str]:
    return [item["title"] for item in state["items"]]


# -- los tres ámbitos y la forma de cada resultado ---------------------------------

def test_pista_resultado_completo(env):
    track = env.track(1, "Alfa - Sol", artist=None, channel="Alfa")
    env.mixes[vid(1)] = [
        entry(1, "Alfa - Sol"),  # la propia semilla
        entry(2, "Beta - Luna (Official Video)", channel="BetaVEVO", duration=215.7),
        entry(3, "Noche", channel="Gama - Topic"),
    ]
    state = env.run("track", track)
    assert state["status"] == "done" and state["progress"] == 1.0
    assert [(i["title"], i["artist"]) for i in state["items"]] == [("Luna", "Beta"), ("Noche", "Gama")]
    first = state["items"][0]
    assert first["youtube_url"] == f"https://www.youtube.com/watch?v={vid(2)}"
    assert first["duration"] == 215 and first["reason"] == "Parecida a «Sol» de Alfa"
    assert set(first) == {"kind", "title", "artist", "reason", "seed", "score", "youtube_url", "duration"}
    assert env.reads == [vid(1)]
    assert vid(1) not in str(state["items"])


def test_trabajo_usa_las_pistas_de_la_descarga(env):
    other = env.track(9, "Zeta - Fuera", artist="Zeta")
    response = env.client.post("/api/downloads", json={"mode": "audio", "items": [
        {"url": f"https://www.youtube.com/watch?v={vid(1)}", "title": "Uno"},
        {"url": f"https://www.youtube.com/watch?v={vid(2)}", "title": "Dos"},
    ]})
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + 5
    while env.client.get(f"/api/jobs/{job_id}").json()["status"] not in ("done", "failed"):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    env.mixes[vid(1)] = [entry(5, "Eta - Mar")]
    env.mixes[vid(2)] = [entry(5, "Eta - Mar"), entry(6, "Theta - Aire")]
    env.downloads.clear()
    state = env.run("job", job_id)
    assert sorted(env.reads) == [vid(1), vid(2)] and vid(9) not in env.reads
    assert titles(state) == ["Mar", "Aire"]  # la que recomiendan dos semillas, primero
    assert state["items"][0]["score"] > state["items"][1]["score"]
    assert other and env.downloads == []


def test_biblioteca_semillas_variadas_por_artista(env):
    for n in range(1, 8):  # Alfa tiene 7 pistas; las demás, una
        env.track(n, f"Alfa - Tema {n}", artist="Alfa")
    for n in range(8, 31):
        env.track(n, f"Otro{n} - Tema", artist=f"Otro{n}")
    state = env.run("library")
    assert state["status"] == "done"
    assert len(env.reads) == recommend.MAX_SEEDS
    seeds = {env.db.get_track(f"{n:032x}")["artist"] for n in range(1, 31) if vid(n) in env.reads}
    assert "Alfa" in seeds and len(seeds) == 20  # una sola de Alfa y 19 artistas distintos
    assert sum(vid(n) in env.reads for n in range(1, 8)) == 1


def test_una_sola_pista_es_la_semilla(env):
    env.track(4, "Solo", artist="Alfa")
    env.run("library")
    assert env.reads == [vid(4)]


def test_pick_seeds_reparte_si_hay_pocos_artistas():
    tracks = [{"id": str(n), "extractor": "youtube", "source_id": vid(n), "title": f"T{n}",
               "artist": "A" if n < 4 else "B"} for n in range(1, 6)]
    picked = recommend.pick_seeds(tracks, limit=4)
    assert [s.artist for s in picked] == ["A", "B", "A", "B"]


# -- exclusiones -----------------------------------------------------------------

def test_excluye_biblioteca_y_musica_local(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.track(2, "Beta - Luna (Official Video)", artist="Canal")  # por título
    env.track(3, "Otra cosa", artist="Gama", source_meta='{"artist": "Delta", "track": "Rio"}')
    env.local_file("Épsilon - Luz (Official Audio).mp3")
    env.local_file(f"Zeta - Mar [{vid(7)}].mp3")
    (env.local / "sub").mkdir()
    (env.local / "sub" / "05 - Eta - Cielo.flac").write_bytes(b"x")
    env.mixes[vid(1)] = [
        entry(1, "Alfa - Sol"),
        entry(20, "Beta - Luna"),  # biblioteca: mismo artista y título que el track 2
        entry(21, "Delta - Rio [HD]"),  # biblioteca: por source_meta
        entry(22, "ÉPSILON - luz"),  # local: plegado
        entry(7, "Otro nombre"),  # local: por id de video
        entry(23, "Eta - Cielo"),  # local: con número de pista
        entry(2, "Lo mismo, otro título"),  # biblioteca: por id
        entry(30, "Nueva - Canción"),
    ]
    assert titles(env.run("track", seed)) == ["Canción"]


@pytest.mark.parametrize("variant", [
    "Beta - Luna (Official Video)", "Beta - Luna [Official Audio]", "Beta - Luna (Lyrics)",
    "Beta - Luna | Official Video", "Beta - Luna - Official Music Video", "BETA - LUNA (HD)",
    "Beta - Luna (feat. Otro)", "【MV】Beta - Luna", "Beta - Luna (Video Oficial)",
])
def test_variantes_de_titulo_dan_la_misma_clave(variant):
    artist, song = recommend.parse_song(variant, "Canal")
    assert recommend.pair_key(artist, song) == recommend.pair_key("Beta", "Luna")


def test_titulo_con_parentesis_propio_se_conserva():
    assert recommend.clean_title("Luna (Acoustic Version)") == "Luna (Acoustic Version)"
    assert recommend.clean_title("Hello (Live)") == "Hello (Live)"


def test_canal_con_topic_vevo_y_oficial():
    assert recommend.clean_channel("Beta - Topic") == "Beta"
    assert recommend.clean_channel("BetaVEVO") == "Beta"
    assert recommend.clean_channel("Beta Official") == "Beta"
    assert recommend.clean_channel("Simon and Garfunkel") == "Simon and Garfunkel"
    assert recommend.artist_keys("Simon and Garfunkel") == {"simonandgarfunkel", "simon", "garfunkel"}
    assert recommend.parse_song("Una canción", "Beta - Topic") == ("Beta", "Una canción")
    assert recommend.parse_song("A - B - C", "Canal") == ("A", "B - C")


# -- filtros y límites ---------------------------------------------------------------

def test_descarta_privados_directos_duplicados_y_duraciones_absurdas(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [
        entry(2, "[Private video]"), entry(3, "[Deleted video]"),
        entry(4, "Beta - Oculta", availability="private"),
        entry(5, "Beta - Directo", live_status="is_live"),
        entry(6, "Beta - Pronto", live_status="is_upcoming"),
        entry(7, "Beta - Corta", duration=5), entry(8, "Beta - Maratón", duration=3 * 3600),
        entry(9, "Beta - Sin duración", duration=None),
        entry(10, "Gama - Buena"),
        entry(10, "Gama - Buena"),  # mismo id
        entry(11, "Gama - Buena (Official Video)"),  # misma canción, otro id
    ]
    state = env.run("track", seed)
    assert titles(state) == ["Buena"] and state["items"][0]["youtube_url"].endswith(vid(10))


def test_maximo_dos_por_artista_incluido_el_de_partida(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = (
        [entry(10 + n, f"Alfa - Otra {n}") for n in range(4)]
        + [entry(20 + n, f"Beta - Tema {n}") for n in range(5)]
        + [entry(30, "Gama - Uno")]
    )
    state = env.run("track", seed)
    artists = [i["artist"] for i in state["items"]]
    assert artists.count("Alfa") == 2 and artists.count("Beta") == 2 and artists.count("Gama") == 1


def test_creditos_multiples_cuentan_cada_nombre(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [
        entry(10, "Uno", channel="Beta and Gama"), entry(11, "Dos", channel="Beta & Delta"),
        entry(12, "Tres", channel="Beta, Eta"),  # Beta ya tiene 2
        entry(13, "Cuatro", channel="Eta"),
    ]
    assert titles(env.run("track", seed)) == ["Uno", "Dos", "Cuatro"]


def test_maximo_treinta_en_total(env):
    for n in (1, 2):
        env.track(n, f"Alfa{n} - Sol", artist=f"Alfa{n}")
    for seed in (1, 2):
        env.mixes[vid(seed)] = [entry(100 * seed + n, f"Artista{seed}x{n} - Tema") for n in range(25)]
    state = env.run("library")
    assert len(state["items"]) == recommend.MAX_RESULTS == 30


def test_entradas_raras_y_ids_hostiles_no_rompen_nada(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    long = "x" * 10_000
    env.mixes[vid(1)] = [
        None, "texto", 7, [], {}, {"id": None}, {"id": 12345678901},
        {"id": "../../etc/passwd", "title": "Beta - Malo", "duration": 100},
        {"id": "abcdefghij\n", "title": "Beta - Salto", "duration": 100},  # 11 con salto de línea
        {"id": "short", "title": "Beta - Corto", "duration": 100},
        {"id": "a\"onload=1>", "title": "Beta - Comilla", "duration": 100},
        {"id": vid(5), "title": None, "duration": 100},
        {"id": vid(6), "title": "Beta - Sin canal", "duration": "200"},
        {"id": vid(7), "title": "Beta - Bool", "duration": True},
        {"id": vid(8), "title": "Beta - NaN", "duration": float("nan")},
        {"id": vid(9), "title": "Beta - Neg", "duration": -4},
        {"id": vid(10), "title": f"Beta - {long}", "channel": long, "duration": 100,
         "url": "javascript:alert(1)", "webpage_url": "https://evil.example/"},
        {"id": vid(11), "title": "Gama\u202e - \x00Con\x07control\n\ty\u200b raro", "duration": 100},
    ]
    state = env.run("track", seed)
    assert state["status"] == "done"
    for item in state["items"]:
        assert item["youtube_url"] == f"https://www.youtube.com/watch?v={item['youtube_url'][-11:]}"
        assert "evil" not in str(item) and "javascript" not in str(item)
        for field in ("title", "artist", "reason"):
            assert len(item[field]) <= 160
            assert not any(ord(ch) < 32 or ch in "\u202e\u200b" for ch in item[field]), item
    assert [i["title"] for i in state["items"] if i["artist"] == "Gama"] == ["Concontrol y raro"]


def test_mix_vacio_o_que_no_es_una_lista(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    for value in ([], None, {"id": vid(2)}, "nada"):
        env.mixes[vid(1)] = value
        state = env.run("track", seed, refresh=True)
        assert state["status"] == "done" and state["items"] == [] and state["message"]


# -- fallos, límites, cancelar y cierre ----------------------------------------------------

def test_fallo_parcial_conserva_lo_leido(env):
    for n in (1, 2, 3):
        env.track(n, f"A{n} - Tema", artist=f"A{n}")
    env.mixes[vid(1)] = [entry(10, "Beta - Uno")]
    env.mixes[vid(2)] = OSError("sin red /secreto/ruta")
    env.mixes[vid(3)] = [entry(11, "Gama - Dos")]
    state = env.run("library")
    assert state["status"] == "done" and sorted(titles(state)) == ["Dos", "Uno"]
    assert "1 de 3" in state["message"] and "/secreto" not in state["message"]


def test_limite_de_youtube_se_detiene_y_conserva(env):
    for n in (1, 2, 3):
        env.track(n, f"A{n} - Tema", artist=f"A{n}")
    order = recommend.pick_seeds(env.db.recommend_tracks())
    env.mixes[order[0].video_id] = [entry(10, "Beta - Uno")]
    env.mixes[order[1].video_id] = identify.RateLimited("YouTube está limitando las lecturas.")
    state = env.run("library")
    assert state["status"] == "limited" and titles(state) == ["Uno"]
    assert "limitando" in state["message"] and len(env.reads) == 2


def test_tres_fallos_seguidos_paran(env):
    for n in range(1, 6):
        env.track(n, f"A{n} - Tema", artist=f"A{n}")
    for n in range(1, 6):
        env.mixes[vid(n)] = RuntimeError("boom")
    state = env.run("library")
    assert state["status"] == "failed" and state["items"] == [] and len(env.reads) == recommend.MAX_FAILURES


def test_cancelar(env):
    for n in (1, 2, 3):
        env.track(n, f"A{n} - Tema", artist=f"A{n}")
    env.gate = threading.Event()
    assert env.start("library").status_code == 202
    deadline = time.monotonic() + 3
    while not env.reads and time.monotonic() < deadline:
        time.sleep(0.01)
    assert env.client.post("/api/recommendations/cancel", json={}).status_code == 202
    env.gate.set()
    state = env.wait("library")
    assert state["status"] == "cancelled" and state["items"] == [] and len(env.reads) == 1
    assert env.db.get_recommendation("library") is None  # lo cancelado no se guarda


def test_dos_tandas_a_la_vez_es_409(env):
    env.track(1, "A - Uno", artist="A")
    env.track(2, "B - Dos", artist="B")
    env.gate = threading.Event()
    assert env.start("track", f"{1:032x}").status_code == 202
    for scope, ident in (("track", f"{2:032x}"), ("library", None), ("track", f"{1:032x}")):
        response = env.start(scope, ident)
        assert response.status_code == 409 and response.json()["error"]["code"] == "conflict"
    env.gate.set()
    assert env.wait("track", f"{1:032x}")["status"] == "done"


class _Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, payload: dict) -> None:
        self.events.append((event, payload))


def _recommender(tmp_path: Path, reader, pause: float = 0.0):
    db = Database(tmp_path / "otra.db")
    local = LocalLibrary(tmp_path / "vacia")
    bus = _Bus()
    return db, bus, recommend.Recommender(db, bus, local, reader, pause=pause)


def test_cierre_a_la_mitad(tmp_path):
    db, bus, recommender = _recommender(tmp_path, lambda video_id: time.sleep(0.2) or [])
    seeds = [recommend.Seed(vid(n), f"{n:032x}", "T", f"A{n}") for n in range(1, 6)]
    recommender.start("library", None, "library", seeds)
    started = time.monotonic()
    recommender.close()
    assert time.monotonic() - started < 3
    assert recommender.state()["status"] == "cancelled"
    assert not recommender._thread.is_alive()
    assert bus.events[-1][0] == "recommend" and bus.events[-1][1]["status"] == "cancelled"
    db.close()


def test_pausa_entre_lecturas_y_sse(tmp_path):
    times: list[float] = []
    db, bus, recommender = _recommender(
        tmp_path, lambda video_id: times.append(time.monotonic()) or [], pause=0.15
    )
    seeds = [recommend.Seed(vid(n), f"{n:032x}", "T", f"A{n}") for n in range(1, 4)]
    recommender.start("library", None, "library", seeds)
    recommender._thread.join(5)
    assert all(b - a >= 0.14 for a, b in zip(times, times[1:])) and len(times) == 3
    assert {event for event, _ in bus.events} == {"recommend"}
    assert [p["status"] for _, p in bus.events][-1] == "done" and bus.events[-1][1]["done"] == 3
    db.close()


def test_la_pausa_real_es_de_un_segundo_o_mas(monkeypatch):
    monkeypatch.undo()
    assert recommend.PAUSE >= 1.0


# -- caché y refresh ------------------------------------------------------------------

def test_cache_24h_y_refresh(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [entry(2, "Beta - Luna")]
    first = env.run("track", seed)
    assert env.reads == [vid(1)] and first["created_at"]
    cached = env.start("track", seed)
    assert cached.status_code == 200 and titles(cached.json()) == ["Luna"] and env.reads == [vid(1)]
    assert env.client.get("/api/recommendations", params={"scope": "track", "id": seed}).json()["status"] == "done"
    env.mixes[vid(1)] = [entry(3, "Gama - Mar")]
    refreshed = env.start("track", seed, refresh=True)
    assert refreshed.status_code == 202
    assert titles(env.wait("track", seed)) == ["Mar"] and len(env.reads) == 2
    # vencida a las 24 h: se vuelve a calcular
    old = "2020-01-01T00:00:00Z"
    env.db.save_recommendation(f"track:{seed}", {"status": "done", "items": []}, old)
    assert env.start("track", seed).status_code == 202
    env.wait("track", seed)


def test_get_sin_nada_guardado_esta_en_reposo(env):
    state = env.client.get("/api/recommendations", params={"scope": "library"}).json()
    assert state["status"] == "idle" and state["items"] == []
    assert env.client.get("/api/recommendations", params={"scope": "track", "id": "zz"}).json()["status"] == "idle"
    assert env.client.get("/api/recommendations", params={"scope": "otro"}).status_code == 422


def test_parcial_limitado_se_guarda_pero_no_sirve_de_cache(env):
    for n in (1, 2):
        env.track(n, f"A{n} - Tema", artist=f"A{n}")
    order = recommend.pick_seeds(env.db.recommend_tracks())
    env.mixes[order[0].video_id] = [entry(10, "Beta - Uno")]
    env.mixes[order[1].video_id] = identify.RateLimited("limitado")
    assert env.run("library")["status"] == "limited"
    again = env.start("library")
    assert again.status_code == 202  # no se sirve como si estuviera completo
    env.wait("library")


# -- errores de entrada --------------------------------------------------------------------

def test_pista_o_trabajo_inexistentes_y_cuerpos_malos(env):
    for scope, ident in (("track", f"{99:032x}"), ("track", "no-es-un-id"), ("track", None),
                         ("job", "nada"), ("job", None)):
        response = env.start(scope, ident)
        assert response.status_code == 404, (scope, ident, response.text)
    assert env.start("library", "algo").status_code == 422
    assert env.client.post("/api/recommendations", json={"scope": "x"}).status_code == 422
    assert env.client.post("/api/recommendations", json={"scope": "library", "extra": 1}).status_code == 422
    assert env.client.post("/api/recommendations", json={"scope": "track", "id": "a" * 65}).status_code == 422
    assert env.reads == []


def test_sin_semillas_error_claro_en_espanol(env):
    empty = env.start("library")
    assert empty.status_code == 422 and empty.json()["error"]["code"] == "no_seeds"
    assert "YouTube" in empty.json()["error"]["message"]
    env.db.create_track({
        "id": f"{5:032x}", "source_url": "https://soundcloud.com/a/b", "extractor": "soundcloud",
        "source_id": vid(5), "kind": "audio", "file_name": "o.wav", "container": "wav", "duration": 1.0,
        "title": "Otra fuente", "has_cover": 0, "created_at": "t",
    })
    assert env.start("track", f"{5:032x}").status_code == 422
    env.db.create_track({
        "id": f"{6:032x}", "source_url": "u", "extractor": "youtube", "source_id": "id/malo",
        "kind": "audio", "file_name": "o.wav", "container": "wav", "duration": 1.0,
        "title": "Id raro", "has_cover": 0, "created_at": "t",
    })
    assert env.start("library").status_code == 422 and env.reads == []


# -- lo que pidió el usuario -----------------------------------------------------------------

def test_recomendar_no_crea_trabajos_ni_descarga(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [entry(2, "Beta - Luna")]
    jobs_before = env.client.get("/api/jobs").json()
    tracks_before = env.client.get("/api/tracks").json()
    assert titles(env.run("track", seed)) == ["Luna"]
    env.run("library", refresh=True)
    assert env.client.get("/api/jobs").json() == jobs_before
    assert env.client.get("/api/tracks").json() == tracks_before
    assert env.downloads == []
    assert env.db.conn.execute("SELECT COUNT(*) FROM job_items").fetchone()[0] == 0
    assert not list((env.client.app.state.ctx.data_dir / "biblioteca").iterdir())
    found = sorted(
        (sorted(inner.methods), inner.path)
        for route in env.client.app.routes
        for inner in getattr(getattr(route, "original_router", None), "routes", [])
        if "recommend" in inner.path
    )
    assert [(m, p.rsplit("/recommendations", 1)[1]) for m, p in found] == [
        (["GET"], ""), (["POST"], ""), (["POST"], "/cancel")]


class _FakeYDL:
    created: list[dict] = []
    urls: list[str] = []
    entries: Any = []

    def __init__(self, options: dict) -> None:
        self.options = options
        _FakeYDL.created.append(options)

    def extract_info(self, url: str, download: bool = True) -> Any:
        _FakeYDL.urls.append(url)
        assert download is False
        return {"entries": _FakeYDL.entries}


@pytest.fixture
def fake_ydl(monkeypatch):
    _FakeYDL.created, _FakeYDL.urls, _FakeYDL.entries = [], [], []

    @contextlib.contextmanager
    def fake(options):
        yield _FakeYDL(options)

    monkeypatch.setattr(downloads, "_youtube_dl", fake)
    return _FakeYDL


def test_read_mix_url_construida_sin_cookies_y_con_tope(fake_ydl):
    fake_ydl.entries = iter(
        [{"id": vid(n), "title": f"T{n}", "uploader": "U", "duration": 100, "url": "https://evil.example"}
         for n in range(40)] + [None]
    )
    result = downloads.read_mix(vid(1))
    assert fake_ydl.urls == [f"https://www.youtube.com/watch?v={vid(1)}&list=RD{vid(1)}"]
    assert len(result) == downloads.MIX_LIMIT == 25
    assert all(set(item) == {"id", "title", "channel", "duration", "live_status", "availability"} for item in result)
    options = fake_ydl.created[0]
    assert options["extract_flat"] and options["skip_download"] and options["playlistend"] == 25
    assert not {"cookiefile", "cookiesfrombrowser", "username", "password"} & set(options)
    assert options["socket_timeout"] <= 15 and options["retries"] == 0


@pytest.mark.parametrize("bad", [
    "", "corto", "a" * 12, "abcdefghij\n", "../etc/passwd", "a b c d e f", None, 12345678901, "a;b&list=RDx",
    "ünïcödé-id-", "abcdefghijk\n",
])
def test_read_mix_rechaza_ids_malos_antes_de_formar_la_url(fake_ydl, bad):
    with pytest.raises(SafetyError):
        downloads.read_mix(bad)
    assert fake_ydl.urls == []


@pytest.mark.parametrize("message,expected", [
    ("HTTP Error 429: Too Many Requests", identify.RateLimited),
    ("Sign in to confirm you're not a bot", identify.RateLimited),
    ("Private video. Sign in if you've been granted access", identify.RateLimited),
    ("Video unavailable", DownloadError),
])
def test_read_mix_traduce_limites_y_sesion(monkeypatch, message, expected):
    @contextlib.contextmanager
    def failing(options):
        raise DownloadError(message)
        yield  # pragma: no cover

    monkeypatch.setattr(downloads, "_youtube_dl", failing)
    with pytest.raises(expected):
        downloads.read_mix(vid(1))


def test_read_mix_tiene_tiempo_maximo(monkeypatch):
    release = threading.Event()

    @contextlib.contextmanager
    def slow(options):
        release.wait(3)
        yield _FakeYDL(options)

    monkeypatch.setattr(downloads, "_youtube_dl", slow)
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            downloads.read_mix(vid(1), timeout=0.2)
        assert time.monotonic() - started < 2
    finally:
        release.set()
        # El hilo suelto apuntaría su URL en la lista compartida de _FakeYDL: se espera a que acabe.
        for thread in [t for t in threading.enumerate() if t.name == "musica-mix"]:
            thread.join(5)


def test_no_se_usan_cookies_aunque_esten_activas(tmp_path, local_dir, fake_ydl, monkeypatch):
    path = tmp_path / "privado" / "cookies.txt"
    path.parent.mkdir()
    write_cookies(path, "S3CR3T-valor-largo")
    cookies = Cookies(path, tmp_dir=tmp_path / "datos" / "tmp")
    assert cookies.usable
    used: list[str] = []
    monkeypatch.setattr(Cookies, "temp_copy", lambda self: used.append("copia") or (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(Cookies, "logger", lambda self: used.append("logger") or (_ for _ in ()).throw(AssertionError))
    fake_ydl.entries = [{"id": vid(2), "title": "Beta - Luna", "channel": "Beta", "duration": 120}]
    app = create_app(dist_dir=None, data_dir=tmp_path / "datos", local_dir=local_dir, cookies=cookies)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        env = Env(client, local_dir)
        env.track(1, "Alfa - Sol", artist="Alfa")
        state = env.run("library")
    assert titles(state) == ["Luna"] and used == []
    assert fake_ydl.urls == [f"https://www.youtube.com/watch?v={vid(1)}&list=RD{vid(1)}"]
    assert all("cookiefile" not in options and "logger" not in options for options in fake_ydl.created)
    assert "S3CR3T" not in str(state)
    assert not list((tmp_path / "datos" / "tmp").glob("cookies-*"))



# -- títulos reales de YouTube (corrección) -------------------------------------------

@pytest.mark.parametrize("title,channel,expected", [
    ("YOASOBI「アイドル」 Official Music Video", "YOASOBI and Echoes", ("YOASOBI", "アイドル")),
    ("YOASOBI「怪物」Official Music Video\u3000(YOASOBI - Monster)", "YOASOBI and Echoes", ("YOASOBI", "怪物")),
    ("YOASOBI「ハルジオン・Halzion」Official Music Video", "YOASOBI and Echoes", ("YOASOBI", "ハルジオン・Halzion")),
    ("Creepy Nuts「Bling-Bang-Bang-Born」×TV Anime「マッシュル-MASHLE-」 Collaboration Music Video",
     "Creepy Nuts", ("Creepy Nuts", "Bling-Bang-Bang-Born")),
    ("Paramore: Decode [OFFICIAL VIDEO]", "Paramore", ("Paramore", "Decode")),
    ("DragonForce - Through the Fire and Flames (Official Video)", "DragonForce",
     ("DragonForce", "Through the Fire and Flames")),
    ("「夜に駆ける」 Official Video", "YOASOBI", ("YOASOBI", "夜に駆ける")),
    ("Cosa: Otra", "Otro Canal", ("Otro Canal", "Cosa: Otra")),
])
def test_parse_song_titulos_reales(title, channel, expected):
    assert recommend.parse_song(title, channel) == expected


def test_tope_por_artista_con_variantes_de_yoasobi(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [
        entry(2, "YOASOBI「アイドル」 Official Music Video", channel="YOASOBI and Echoes"),
        entry(3, "YOASOBI「怪物」Official Music Video\u3000(YOASOBI - Monster)", channel="YOASOBI and Echoes"),
        entry(4, "YOASOBI「ハルジオン・Halzion」Official Music Video", channel="YOASOBI and Echoes"),
    ]
    state = env.run("track", seed)
    assert titles(state) == ["アイドル", "怪物"]


def test_excluye_cancion_de_la_biblioteca_con_titulo_japones(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.track(5, "アイドル", artist="YOASOBI")
    env.mixes[vid(1)] = [
        entry(2, "YOASOBI「アイドル」 Official Music Video", channel="YOASOBI and Echoes"),
        entry(3, "Beta - Luna"),
    ]
    assert titles(env.run("track", seed)) == ["Luna"]


# -- caché al servir y cierre con lector bloqueado --------------------------------------

def test_cache_reaplica_exclusiones_sin_leer(env):
    seed = env.track(1, "Alfa - Sol", artist="Alfa")
    env.mixes[vid(1)] = [entry(2, "Beta - Luna"), entry(3, "Gama - Mar")]
    assert titles(env.run("track", seed)) == ["Luna", "Mar"]
    env.track(2, "Luna", artist="Beta")  # se descarga después
    cached = env.start("track", seed)
    assert cached.status_code == 200 and titles(cached.json()) == ["Mar"]
    got = env.client.get("/api/recommendations", params={"scope": "track", "id": seed}).json()
    assert titles(got) == ["Mar"]
    env.local_file("Gama - Mar.wav")
    assert titles(env.start("track", seed).json()) == []
    assert env.reads == [vid(1)]


def test_cancel_y_close_con_lector_bloqueado(tmp_path):
    release = threading.Event()
    db, bus, recommender = _recommender(tmp_path, lambda video_id: release.wait(20) or [])
    seeds = [recommend.Seed(vid(n), f"{n:032x}", "T", f"A{n}") for n in range(1, 4)]
    recommender.start("library", None, "library", seeds)
    time.sleep(0.2)
    started = time.monotonic()
    recommender.cancel()
    recommender._thread.join(2)
    assert time.monotonic() - started < 2 and not recommender._thread.is_alive()
    assert recommender.state()["status"] == "cancelled"
    recommender.start("library", None, "library", seeds)
    time.sleep(0.2)
    started = time.monotonic()
    recommender.close()
    assert time.monotonic() - started < 2 and not recommender._thread.is_alive()
    assert recommender.state()["status"] == "cancelled"
    db.close()
    release.set()
    time.sleep(0.3)  # el lector suelto termina sin tocar la base cerrada
    assert recommender.state()["status"] == "cancelled"

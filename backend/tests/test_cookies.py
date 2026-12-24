"""Cookies de YouTube: estados, copia temporal, privacidad y reintentos (sin red)."""

from __future__ import annotations

import hashlib
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Optional

import pytest
import yt_dlp
from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadError

from app import cookies as cookie_store
from app import downloads, safety
from app.cookies import Cookies
from app.jobs import DownloadResult, ItemSpec
from app.main import create_app
from app.safety import ApiError, MediaInfo

from conftest import fake_analyzer, wait_job, write_tiny_wav

HOUR = 3600
VIDEO = "https://www.youtube.com/watch?v=abc"


def _line(domain: str, name: str, value: str, expires: int) -> str:
    return f"{domain}\tTRUE\t/\tTRUE\t{expires}\t{name}\t{value}\n"


def write_cookies(
    path: Path, secret: str, *, expires: Optional[int] = None, name: str = "SAPISID",
    domain: str = ".youtube.com", header: bool = True,
) -> str:
    when = int(time.time()) + 400 * 24 * HOUR if expires is None else expires
    text = "# Netscape HTTP Cookie File\n" if header else ""
    text += _line(domain, name, secret, when) + _line(domain, "PREF", "f1=50000000", when)
    path.write_text(text)
    path.chmod(0o600)
    return secret


@pytest.fixture
def secret() -> str:
    return "S3CR3T" + uuid.uuid4().hex


@pytest.fixture
def cookie_path(tmp_path: Path) -> Path:
    return tmp_path / "privado" / "mi-youtube-cookies.txt"


@pytest.fixture
def active(cookie_path: Path, tmp_path: Path, secret: str) -> Cookies:
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    return Cookies(cookie_path, tmp_dir=tmp_path / "datos" / "tmp")


# -- estados (A4) --------------------------------------------------------------

def test_sin_variable_es_unset():
    state = Cookies(None).state()
    assert state["status"] == "unset" and state["expires"] is None and state["mode"] == "fallback"


def test_variables_de_entorno(monkeypatch, cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    monkeypatch.setenv("MUSICA_COOKIES", str(cookie_path))
    monkeypatch.setenv("MUSICA_COOKIES_MODE", "always")
    state = Cookies.from_env().state()
    assert state["status"] == "active" and state["mode"] == "always"
    monkeypatch.setenv("MUSICA_COOKIES_MODE", "otra-cosa")
    assert Cookies.from_env().mode == "fallback"


def test_archivo_inexistente_es_invalid(tmp_path):
    assert Cookies(tmp_path / "no-existe.txt").status == "invalid"


def test_carpeta_es_invalid(tmp_path):
    assert Cookies(tmp_path).status == "invalid"


def test_formato_invalido(cookie_path):
    cookie_path.parent.mkdir()
    cookie_path.write_text("esto no es un archivo de cookies\n")
    assert Cookies(cookie_path).status == "invalid"


def test_demasiado_grande(cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    with open(cookie_path, "a") as handle:
        handle.write("#" + "x" * cookie_store.MAX_BYTES + "\n")
    assert Cookies(cookie_path).status == "invalid"


def test_sin_cookies_de_sesion(cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret, name="OTRA")
    assert Cookies(cookie_path).status == "invalid"
    write_cookies(cookie_path, secret, domain=".example.com")
    assert Cookies(cookie_path).status == "invalid"


def test_vencidas(cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret, expires=int(time.time()) - HOUR)
    state = Cookies(cookie_path).state()
    assert state["status"] == "expired" and state["expires"] is None


def test_activas_con_fecha_de_vencimiento(active):
    state = active.state()
    assert state["status"] == "active"
    assert len(state["expires"]) == 10 and state["expires"][4] == "-"
    assert active.usable


def test_cookie_de_sesion_sin_fecha_cuenta_como_activa(cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret, expires=0, name="__Secure-3PAPISID")
    state = Cookies(cookie_path).state()
    assert state["status"] == "active" and state["expires"] is None


def test_rejected_por_aviso_de_yt_dlp_y_se_limpia_al_cambiar_el_archivo(active, cookie_path):
    quiet = active.logger()
    quiet.warning("otro aviso cualquiera")
    assert active.status == "active"
    quiet.warning("WARNING: The provided YouTube account cookies are no longer valid.")
    assert active.state()["status"] == "rejected" and not active.usable
    time.sleep(0.01)
    write_cookies(cookie_path, "otro-valor-nuevo-" + "x" * 5)
    assert active.status == "active"


def test_el_archivo_se_vuelve_a_validar_al_cambiar(active, cookie_path, secret):
    cookie_path.write_text("basura")
    assert active.status == "invalid"
    write_cookies(cookie_path, secret)
    assert active.status == "active"


@pytest.mark.skipif(os.name == "nt", reason="los permisos POSIX no existen en Windows")
def test_aviso_de_permisos_sin_ruta(cookie_path, secret, caplog):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    cookie_path.chmod(0o644)
    with caplog.at_level(logging.WARNING, logger="musica.cookies"):
        Cookies(cookie_path)
    assert "chmod 600" in caplog.text
    assert str(cookie_path) not in caplog.text and cookie_path.name not in caplog.text


def test_sin_aviso_de_permisos_en_windows(cookie_path, secret, caplog, monkeypatch):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    if os.name != "nt":
        cookie_path.chmod(0o644)
    monkeypatch.setattr(cookie_store, "_IS_WINDOWS", True)
    with caplog.at_level(logging.WARNING, logger="musica.cookies"):
        assert Cookies(cookie_path).status == "active"
    assert caplog.text == ""


# -- copia temporal (A2) ----------------------------------------------------------

def _digest(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


def test_copia_0600_igual_y_borrada(active, cookie_path):
    with active.temp_copy() as copy:
        assert copy != cookie_path and copy.parent == active.tmp_dir
        assert copy.read_bytes() == cookie_path.read_bytes()
        if os.name != "nt":
            assert copy.stat().st_mode & 0o777 == 0o600
    assert list(active.tmp_dir.glob("cookies-*.txt")) == []


def test_copia_de_produccion_va_al_temporal_del_sistema(active, cookie_path, monkeypatch, tmp_path):
    system_tmp = tmp_path / "system-tmp"
    monkeypatch.setattr(cookie_store.tempfile, "gettempdir", lambda: str(system_tmp))
    cookies = Cookies(cookie_path)
    with cookies.temp_copy() as copy:
        assert copy.parent == system_tmp
        if os.name != "nt":
            assert copy.stat().st_mode & 0o777 == 0o600
    assert not list(system_tmp.glob("cookies-*.txt"))


def test_copia_borrada_aunque_falle(active):
    with pytest.raises(ValueError):
        with active.temp_copy():
            raise ValueError("boom")
    assert list(active.tmp_dir.glob("cookies-*.txt")) == []


def test_sin_cookies_activas_no_hay_copia(tmp_path):
    with pytest.raises(RuntimeError):
        with Cookies(None, tmp_dir=tmp_path).temp_copy():
            pass


def test_yt_dlp_real_no_toca_el_original(active, cookie_path):
    """yt-dlp abre y cierra (guarda el jar al salir) sin red: solo la copia cambia."""
    before = _digest(cookie_path)
    options = downloads.analyze_options(False)
    with downloads._with_cookies(options, active, True) as used:
        assert used["cookiefile"] != str(cookie_path)
        with yt_dlp.YoutubeDL(used):
            assert Path(used["cookiefile"]).is_file()
    assert _digest(cookie_path) == before
    assert list(active.tmp_dir.glob("cookies-*.txt")) == []


def test_sin_use_cookies_no_hay_cookiefile(active):
    options = downloads.analyze_options(False)
    with downloads._with_cookies(options, active, False) as used:
        assert "cookiefile" not in used and "logger" not in used


def test_limpieza_de_copias_huerfanas(active):
    active.tmp_dir.mkdir(parents=True, exist_ok=True)
    stale = active.tmp_dir / f"cookies-{uuid.uuid4().hex}.txt"
    stale.write_text("x")
    other = active.tmp_dir / "otra-cosa.txt"
    other.write_text("x")
    active.cleanup_orphans()
    assert not stale.exists() and other.exists()


def test_limpieza_temporal_no_toca_una_copia_reciente(monkeypatch, tmp_path):
    system_tmp = tmp_path / "system-tmp"
    system_tmp.mkdir()
    monkeypatch.setattr(cookie_store.tempfile, "gettempdir", lambda: str(system_tmp))
    recent = system_tmp / f"cookies-{uuid.uuid4().hex}.txt"
    recent.write_text("x")
    Cookies(None).cleanup_orphans()
    assert recent.exists()


def test_el_arranque_limpia_huerfanas(tmp_path, cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    data = tmp_path / "datos"
    (data / "tmp").mkdir(parents=True)
    stale = data / "tmp" / f"cookies-{uuid.uuid4().hex}.txt"
    stale.write_text(secret)
    app = create_app(dist_dir=None, data_dir=data, cookies=Cookies(cookie_path, tmp_dir=data / "tmp"))
    with TestClient(app, base_url="http://127.0.0.1:8765"):
        assert not stale.exists()


# -- redacción y privacidad (A3) ---------------------------------------------------

def test_redact_quita_ruta_nombre_y_copia(active, cookie_path):
    copy = active.tmp_dir / f"cookies-{uuid.uuid4().hex}.txt"
    text = f"could not load {cookie_path}; file {cookie_path.name} and {copy}"
    clean = cookie_store.redact(text)
    assert str(cookie_path) not in clean and cookie_path.name not in clean
    assert str(copy) not in clean and copy.name not in clean
    assert cookie_store.redact(None) == ""


def test_errores_de_yt_dlp_con_la_ruta_salen_limpios(active, cookie_path):
    exc = DownloadError(f"ERROR: failed to load cookies from {cookie_path}: formato roto")
    error = downloads.map_ytdlp_error(exc)
    assert str(cookie_path) not in error.message and cookie_path.name not in error.message
    assert str(cookie_path) not in safety.shorten_for_error(exc)
    assert str(cookie_path) not in safety.error_fields(str(exc))["error_detail"]


def _client(tmp_path, cookies, downloader=None, analyzer=fake_analyzer):
    app = create_app(
        dist_dir=None, data_dir=tmp_path / "datos", analyzer=analyzer,
        downloader=downloader, cookies=cookies,
    )
    return TestClient(app, base_url="http://127.0.0.1:8765")


def _wav_result(tmp_path: Path, spec: ItemSpec) -> DownloadResult:
    path = write_tiny_wav(tmp_path / "datos" / "tmp" / spec.job_id / f"{spec.item_id}.wav")
    return DownloadResult(
        kind=spec.mode, extractor="youtube", source_id=spec.url, source_url=spec.url,
        title="Canción", artist="Canal",
        media=MediaInfo("wav", None, "pcm_s16le", None, 0.2, path),
    )


def _start(client: TestClient) -> dict:
    response = client.post("/api/downloads", json={"mode": "audio", "items": [{"url": VIDEO}]})
    assert response.status_code == 202, response.text
    return wait_job(client, response.json()["job_id"])


def test_nada_filtra_la_ruta_ni_el_valor(tmp_path, active, cookie_path, secret, caplog):
    def downloader(spec, report, cancel, find_existing):
        raise DownloadError(f"ERROR: cookies {cookie_path} con {cookie_path.name} falló")

    caplog.set_level(logging.DEBUG)
    with _client(tmp_path, active, downloader) as client:
        job = _start(client)
        assert job["status"] == "failed"
        bodies = [
            client.get("/api/integrations").text,
            client.get(f"/api/jobs/{job['id']}").text,
            client.get("/api/jobs").text,
        ]
    bodies.append(caplog.text)
    for body in bodies:
        assert secret not in body
        assert str(cookie_path) not in body and cookie_path.name not in body
        assert str(cookie_path.parent) not in body


def test_integraciones_para_cada_estado(tmp_path, cookie_path, secret):
    cookie_path.parent.mkdir()
    with _client(tmp_path, Cookies(None)) as client:
        assert client.get("/api/integrations").json()["cookies"]["status"] == "unset"
    with _client(tmp_path, Cookies(cookie_path)) as client:
        assert client.get("/api/integrations").json()["cookies"]["status"] == "invalid"
    cookie_path.write_text("nada")
    with _client(tmp_path, Cookies(cookie_path)) as client:
        assert client.get("/api/integrations").json()["cookies"]["status"] == "invalid"
    write_cookies(cookie_path, secret, expires=int(time.time()) - HOUR)
    with _client(tmp_path, Cookies(cookie_path)) as client:
        assert client.get("/api/integrations").json()["cookies"]["status"] == "expired"
    write_cookies(cookie_path, secret)
    cookies = Cookies(cookie_path)
    with _client(tmp_path, cookies) as client:
        data = client.get("/api/integrations").json()["cookies"]
        assert data["status"] == "active" and data["mode"] == "fallback" and data["expires"]
        assert set(data) == {"status", "message", "expires", "mode", "source", "can_save"}
        assert data["source"] == "env" and data["can_save"] is False  # sin carpeta privada propia
        cookies.logger().warning("Your cookies are no longer valid")
        assert client.get("/api/integrations").json()["cookies"]["status"] == "rejected"


# -- login_required y reintento (A5) -----------------------------------------------

def test_login_required_se_clasifica():
    assert safety.classify_error("ERROR: Sign in to confirm your age") == "login_required"
    assert safety.classify_error("Private video. Sign in if you've been granted access") == "login_required"
    assert safety.classify_error("Sign in to confirm you're not a bot") == "bot_check"
    assert safety.classify_error("This video is private") == "unavailable"
    error = downloads.map_ytdlp_error(DownloadError("Sign in to confirm your age"))
    assert error.code == "login_required"


def test_login_required_sin_cookies_pide_configurarlas(tmp_path):
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        raise DownloadError("ERROR: Sign in to confirm your age. This video may be inappropriate")

    with _client(tmp_path, Cookies(None), downloader) as client:
        job = _start(client)
        item = client.get(f"/api/jobs/{job['id']}").json()["items"][0]
    assert calls == [False]
    assert item["error_kind"] == "login_required"
    assert "Ajustes" in item["error"] and "MUSICA_COOKIES" not in item["error"]


def test_login_required_con_cookies_activas_reintenta_una_vez(tmp_path, active):
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        if not spec.use_cookies:
            raise DownloadError("ERROR: Sign in to confirm your age")
        return _wav_result(tmp_path, spec)

    with _client(tmp_path, active, downloader) as client:
        job = _start(client)
    assert calls == [False, True]
    assert job["status"] == "done"


def test_bot_check_tambien_reintenta_y_si_falla_otra_vez_no_hay_tercero(tmp_path, active):
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        raise DownloadError("Sign in to confirm you're not a bot")

    with _client(tmp_path, active, downloader) as client:
        job = _start(client)
        item = client.get(f"/api/jobs/{job['id']}").json()["items"][0]
    assert calls == [False, True]
    assert item["error_kind"] == "bot_check"


def test_otros_errores_no_reintentan(tmp_path, active):
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        raise DownloadError("Video unavailable")

    with _client(tmp_path, active, downloader) as client:
        _start(client)
    assert calls == [False]


def test_modo_always_usa_cookies_desde_el_primer_intento(tmp_path, cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret)
    cookies = Cookies(cookie_path, mode="always", tmp_dir=tmp_path / "datos" / "tmp")
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        return _wav_result(tmp_path, spec)

    with _client(tmp_path, cookies, downloader) as client:
        assert _start(client)["status"] == "done"
    assert calls == [True]


def test_cookies_no_activas_no_reintentan(tmp_path, cookie_path):
    cookie_path.parent.mkdir()
    cookie_path.write_text("basura")
    calls = []

    def downloader(spec, report, cancel, find_existing):
        calls.append(spec.use_cookies)
        raise DownloadError("Sign in to confirm your age")

    with _client(tmp_path, Cookies(cookie_path), downloader) as client:
        _start(client)
    assert calls == [False]


def test_analyze_reintenta_con_cookies(tmp_path, active):
    calls = []

    def analyzer(url, playlist, find_existing, use_cookies=False):
        calls.append(use_cookies)
        if not use_cookies:
            raise ApiError(403, "login_required", "Sign in to confirm your age")
        return fake_analyzer(url, playlist, find_existing)

    with _client(tmp_path, active, analyzer=analyzer) as client:
        response = client.post("/api/analyze", json={"url": VIDEO, "playlist": False})
    assert response.status_code == 200 and calls == [False, True]


def test_analyze_login_required_sin_cookies(tmp_path):
    def analyzer(url, playlist, find_existing, use_cookies=False):
        raise ApiError(403, "login_required", "Sign in to confirm your age")

    with _client(tmp_path, Cookies(None), analyzer=analyzer) as client:
        response = client.post("/api/analyze", json={"url": VIDEO, "playlist": False})
    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "login_required" and "Ajustes" in error["message"]


def test_analyze_con_cookies_caducadas_dice_que_caducaron(tmp_path, cookie_path, secret):
    cookie_path.parent.mkdir()
    write_cookies(cookie_path, secret, expires=int(time.time()) - HOUR)

    def analyzer(url, playlist, find_existing, use_cookies=False):
        raise ApiError(403, "login_required", "Sign in to confirm your age")

    with _client(tmp_path, Cookies(cookie_path), analyzer=analyzer) as client:
        error = client.post("/api/analyze", json={"url": VIDEO, "playlist": False}).json()["error"]
    assert "caducaron" in error["message"]


# -- valores de cookies (A3, corrección) -----------------------------------------------

def test_redact_quita_los_valores_y_los_actualiza(active, cookie_path, secret):
    assert secret not in cookie_store.redact(f"error con {secret} dentro")
    nuevo = "NUEVO" + uuid.uuid4().hex
    time.sleep(0.01)
    write_cookies(cookie_path, nuevo)
    assert active.status == "active"
    assert nuevo not in cookie_store.redact(f"x {nuevo} y")
    assert secret in cookie_store.redact(f"x {secret} y")  # el valor viejo ya no se guarda


def test_valor_corto_de_sesion_se_redacta_y_el_de_otra_cookie_no(cookie_path):
    cookie_path.parent.mkdir()
    when = int(time.time()) + 400 * 24 * HOUR
    cookie_path.write_text(
        "# Netscape HTTP Cookie File\n"
        + _line(".youtube.com", "SAPISID", "xy7", when)
        + _line(".youtube.com", "__Secure-3PSIDCC", "q9", when)
        + _line(".youtube.com", "PREF", "tz", when)
        + _line(".youtube.com", "OTRA", "corto", when)
    )
    Cookies(cookie_path)
    text = "valores xy7 q9 tz corto"
    clean = cookie_store.redact(text)
    assert "xy7" not in clean and "q9" not in clean
    assert "tz" in clean and "corto" in clean


@pytest.mark.parametrize("cambio", ["", "#" + "x" * (cookie_store.MAX_BYTES + 1), "borrar"])
def test_la_cache_de_valores_se_limpia_en_retornos_invalidos(active, cookie_path, secret, cambio):
    assert secret not in cookie_store.redact(secret)
    time.sleep(0.01)
    if cambio == "borrar":
        cookie_path.unlink()
    else:
        cookie_path.write_text(cambio)
    assert active.status == "invalid"
    assert cookie_store.redact(secret) == secret


def test_archivo_leido_pero_invalido_sigue_redactando_sus_valores(cookie_path):
    cookie_path.parent.mkdir()
    falso = "FALS0" + uuid.uuid4().hex
    corto = "zq9"
    expires = int(time.time()) + 99 * HOUR
    # Sin cookie de sesión.
    cookie_path.write_text(_line(".youtube.com", "PREF", falso, expires))
    cookies = Cookies(cookie_path)
    assert cookies.status == "invalid"
    assert cookie_store.redact(f"x {falso} y") == "x <cookies> y"
    # Mal formado: se lee, pero no es un cookies.txt válido.
    time.sleep(0.01)
    cookie_path.write_text(
        "esto no es netscape\n" + _line(".youtube.com", "SAPISID", corto, expires)
    )
    assert cookies.status == "invalid"
    assert cookie_store.redact(f"x {corto} y") == "x <cookies> y"


def test_un_error_con_el_valor_no_sale_en_api_sse_base_ni_logs(
    tmp_path, active, secret, caplog
):
    short = "q7z"  # valor corto de otra cookie de sesión
    with open(active._path, "a") as handle:
        handle.write(_line(".youtube.com", "__Secure-1PSID", short, int(time.time()) + 99 * HOUR))
    time.sleep(0.01)
    assert active.status == "active"

    def downloader(spec, report, cancel, find_existing):
        raise DownloadError(f"ERROR: Sign in required; SAPISID={secret} PSID={short} rechazado")

    caplog.set_level(logging.DEBUG)
    app = create_app(
        dist_dir=None, data_dir=tmp_path / "datos", analyzer=fake_analyzer,
        downloader=downloader, cookies=active,
    )
    events = []
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        ctx = app.state.ctx
        original = ctx.bus.publish
        ctx.bus.publish = lambda event, payload: (events.append((event, payload)), original(event, payload))
        job = _start(client)
        bodies = [client.get(f"/api/jobs/{job['id']}").text, client.get("/api/jobs").text]
        rows = ctx.db.conn.execute("SELECT error, error_detail FROM job_items").fetchall()
        def analyzer(url, playlist, find_existing, use_cookies=False):
            raise downloads.map_ytdlp_error(DownloadError(f"Sign in; {secret} {short}"))
        ctx.analyzer = analyzer
        response = client.post("/api/analyze", json={"url": VIDEO, "playlist": False})
        bodies.append(response.text)
    assert any("login_required" in body for body in bodies[:1])
    assert events and secret not in repr(events) and short not in repr(events)
    assert rows and all(
        secret not in str(tuple(row)) and short not in str(tuple(row)) for row in rows
    )
    for body in bodies:
        assert secret not in body and short not in body
    assert secret not in caplog.text and short not in caplog.text


# -- bloqueo lateral sin fcntl (Windows) ------------------------------------------

class _FakeMsvcrt:
    """msvcrt.locking sobre flock para ejercitar la ruta de Windows en cualquier sistema."""

    LK_LOCK, LK_NBLCK, LK_UNLCK = 1, 2, 0

    @staticmethod
    def locking(fd, mode, nbytes):
        import fcntl as real

        if mode == _FakeMsvcrt.LK_UNLCK:
            real.flock(fd, real.LOCK_UN)
        else:
            real.flock(fd, real.LOCK_EX | (real.LOCK_NB if mode == _FakeMsvcrt.LK_NBLCK else 0))


@pytest.fixture(params=["fcntl", "msvcrt"])
def lock_backend(request, monkeypatch):
    if request.param == "msvcrt":
        if os.name == "nt":
            pytest.skip("msvcrt real: cubierto por la variante nativa")
        monkeypatch.setattr(cookie_store, "fcntl", None)
        monkeypatch.setattr(cookie_store, "msvcrt", _FakeMsvcrt)
    elif os.name == "nt":
        pytest.skip("fcntl no existe en Windows")
    elif cookie_store.fcntl is None:
        pytest.skip("fcntl no disponible")
    return request.param


@pytest.fixture
def native_lock():
    if cookie_store.fcntl is None and cookie_store.msvcrt is None:
        pytest.skip("sin mecanismo de bloqueo")


def test_limpieza_no_borra_una_copia_en_uso(active, lock_backend):
    other = Cookies(None, tmp_dir=active.tmp_dir)
    with active.temp_copy() as copy:
        other.cleanup_orphans()
        assert copy.exists()
    assert list(active.tmp_dir.glob("cookies-*")) == []


def test_limpieza_borra_huerfana_sin_bloqueo_y_no_deja_bloqueos(active, lock_backend):
    active.tmp_dir.mkdir(parents=True, exist_ok=True)
    stale = active.tmp_dir / f"cookies-{uuid.uuid4().hex}.txt"
    stale.write_text("x")
    active.cleanup_orphans()
    assert list(active.tmp_dir.glob("cookies-*")) == []


def test_sin_mecanismo_de_bloqueo_no_se_borra_nada(active, monkeypatch):
    monkeypatch.setattr(cookie_store, "fcntl", None)
    monkeypatch.setattr(cookie_store, "msvcrt", None)
    active.tmp_dir.mkdir(parents=True, exist_ok=True)
    stale = active.tmp_dir / f"cookies-{uuid.uuid4().hex}.txt"
    stale.write_text("x")
    active.cleanup_orphans()
    assert stale.exists()


def test_limpieza_con_otro_proceso_real(active, native_lock, tmp_path):
    import subprocess
    import sys

    script = (
        "import sys,time\n"
        "from pathlib import Path\n"
        "from app.cookies import Cookies\n"
        "c=Cookies(Path(sys.argv[1]),tmp_dir=Path(sys.argv[2]))\n"
        "c.refresh() if hasattr(c,'refresh') else None\n"
        "with c.temp_copy() as p:\n"
        "    print(p,flush=True)\n"
        "    sys.stdin.readline()\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(active._path), str(active.tmp_dir)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        cwd=Path(__file__).resolve().parents[1],
    )
    try:
        copy = Path(proc.stdout.readline().strip())
        assert copy.exists()
        active.cleanup_orphans()
        assert copy.exists()
    finally:
        proc.stdin.write("\n")
        proc.stdin.flush()
        proc.wait(timeout=20)
    assert not copy.exists()

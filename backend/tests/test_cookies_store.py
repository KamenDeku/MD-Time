"""Cookies subidas desde Ajustes (criterios A1-A7 de la spec de configuración, fase 1).

Todo ocurre en carpetas temporales y con cookies falsas: ``conftest`` fija ``MUSICA_PRIVADO`` y
``HOME`` en un sandbox, y cada prueba usa además su propia carpeta privada."""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import stat
import threading
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadError

from app import config, downloads
from app import cookies as cookie_store
from app.cookies import APP_FILE, CookieError, Cookies, CookiesUnavailable, NotSaved, parse_upload
from app.main import create_app

from conftest import fake_analyzer
from test_cookies import _line, lock_backend, write_cookies  # noqa: F401  (lock_backend es fixture)

HOUR = 3600
ORIGIN = "http://127.0.0.1:8765"
OK = {"Origin": ORIGIN, "Content-Type": "application/octet-stream"}
HEADER = "# Netscape HTTP Cookie File\n"
FUTURE = int(time.time()) + 400 * 24 * HOUR
POSIX = pytest.mark.skipif(os.name == "nt", reason="permisos POSIX")


def export(*, secret: str, foreign: str = "", extra: str = "", expires: int = FUTURE) -> bytes:
    """Un export típico: YouTube con sesión y, opcionalmente, otros sitios."""
    text = HEADER
    text += _line(".youtube.com", "SAPISID", secret, expires)
    text += _line(".youtube.com", "PREF", "f1=50000000", expires)
    if foreign:
        text += _line(".google.com", "SID", foreign, expires)
        text += _line("accounts.example.org", "tok", foreign + "-2", expires)
        text += _line(".notyoutube.com", "SAPISID", foreign + "-3", expires)
    return (text + extra).encode()


@pytest.fixture
def secret() -> str:
    return "S3CR3T" + uuid.uuid4().hex


@pytest.fixture
def store(tmp_path: Path) -> Path:
    return tmp_path / "config" / "privado"


@pytest.fixture
def cookies(store: Path, tmp_path: Path) -> Cookies:
    return Cookies(None, tmp_dir=tmp_path / "datos" / "tmp", store_dir=store)


@pytest.fixture
def client_for(tmp_path: Path):
    opened: list[TestClient] = []

    def make(jar: Cookies, downloader=None) -> TestClient:
        app = create_app(dist_dir=None, data_dir=tmp_path / "datos", analyzer=fake_analyzer,
                         downloader=downloader, cookies=jar)
        client = TestClient(app, base_url=ORIGIN)
        client.__enter__()
        opened.append(client)
        return client

    yield make
    for client in opened:
        client.__exit__(None, None, None)


def sha(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


# -- la prueba nunca toca la carpeta real -----------------------------------------

def test_las_pruebas_no_apuntan_a_la_carpeta_privada_real(monkeypatch):
    real = Path(os.path.expanduser("~")).parent  # el HOME de prueba vive en el sandbox, no en /home/<usuario>
    private = Path(os.environ["MUSICA_PRIVADO"])
    assert "musica-pruebas-" in str(Path(os.environ["HOME"])) and "privado" in private.name
    monkeypatch.delenv("MUSICA_PRIVADO")
    # Sin la variable, la ruta por defecto cae igualmente en el HOME/XDG del sandbox.
    assert "musica-pruebas-" in str(config.private_dir())
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert "musica-pruebas-" in str(config.private_dir()) and str(real) in str(config.private_dir())
    assert Cookies.from_env()._store_dir is not None and "musica-pruebas-" in str(Cookies.from_env()._store_dir)


def test_private_dir_por_sistema(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSICA_PRIVADO", str(tmp_path / "x"))
    assert config.private_dir() == tmp_path / "x"
    monkeypatch.delenv("MUSICA_PRIVADO")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    if os.name != "nt":
        assert config.private_dir() == tmp_path / "xdg" / "md-time" / "privado"
        monkeypatch.delenv("XDG_CONFIG_HOME")
        assert config.private_dir() == Path.home() / ".config" / "md-time" / "privado"


# -- A1: subir deja «activas» sin reiniciar y la siguiente descarga lo usa ---------------

def test_a1_subir_activa_sin_reiniciar_y_la_descarga_usa_la_copia(client_for, cookies, store, secret):
    client = client_for(cookies)
    before = client.get("/api/integrations").json()["cookies"]
    assert before["status"] == "unset" and before["source"] == "none" and before["can_save"] is True
    response = client.put("/api/cookies", content=export(secret=secret), headers=OK)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ignored"] == 0
    assert body["cookies"]["status"] == "active" and body["cookies"]["source"] == "app"
    assert client.get("/api/integrations").json()["cookies"]["status"] == "active"
    assert cookies.usable
    with downloads._with_cookies(downloads.analyze_options(False), cookies, True) as options:
        copy = Path(options["cookiefile"])
        assert copy != store / APP_FILE and secret in copy.read_text()
    assert not copy.exists()


@pytest.mark.parametrize("variant", ["bom", "crlf", "httponly"])
def test_formatos_de_exportacion_comunes(client_for, cookies, secret, variant):
    raw = export(secret=secret)
    if variant == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif variant == "crlf":
        raw = raw.replace(b"\n", b"\r\n")
    else:
        raw = raw.replace(b".youtube.com\tTRUE\t/\tTRUE\t", b"#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t", 1)
    client = client_for(cookies)
    assert client.put("/api/cookies", content=raw, headers=OK).status_code == 200
    assert cookies.status == "active"


# -- A2: solo se guarda YouTube -----------------------------------------------------------

def test_a2_solo_se_guarda_youtube(client_for, cookies, store, secret, caplog):
    foreign = "AJENO" + uuid.uuid4().hex
    caplog.set_level(logging.DEBUG)
    client = client_for(cookies)
    response = client.put("/api/cookies", content=export(secret=secret, foreign=foreign), headers=OK)
    assert response.status_code == 200
    assert response.json()["ignored"] == 3
    saved = (store / APP_FILE).read_text()
    assert secret in saved and "PREF" in saved
    for needle in (foreign, "google.com", "example.org", "notyoutube.com"):
        assert needle not in saved
    for text in (response.text, client.get("/api/integrations").text, caplog.text):
        assert foreign not in text and secret not in text
    assert [p.name for p in store.iterdir() if p.name != cookie_store.STORE_LOCK] == [APP_FILE]


def test_dominio_exacto_o_subdominio_no_sufijo():
    raw = HEADER.encode() + (
        _line(".youtube.com", "SAPISID", "valorsesion1", FUTURE)
        + _line("music.youtube.com", "A", "valorotro123", FUTURE)
        + _line("youtube.com.malo.example", "B", "valorajeno12", FUTURE)
        + _line("notyoutube.com", "C", "valorajeno13", FUTURE)
        + _line("xyoutube.com", "D", "valorajeno14", FUTURE)
    ).encode()
    parsed = parse_upload(raw)
    assert parsed.ignored == 3
    assert b"valorsesion1" in parsed.data and b"valorotro123" in parsed.data
    assert b"valorajeno" not in parsed.data


def test_la_validacion_de_archivos_externos_ya_no_acepta_sufijos(tmp_path, secret):
    path = tmp_path / "ext.txt"
    path.write_text(HEADER + _line(".notyoutube.com", "SAPISID", secret, FUTURE))
    assert Cookies(path).status == "invalid"


# -- A3: rechazos, y el archivo anterior queda idéntico -------------------------------------

def _bad_cases(secret: str) -> dict[str, tuple[bytes, str]]:
    ok_line = _line(".youtube.com", "SAPISID", secret, FUTURE)
    return {
        "vacio": (b"", "cookies_invalid"),
        "no_netscape": (b"hola mundo\n", "cookies_invalid"),
        "sin_cabecera": (ok_line.encode(), "cookies_invalid"),
        "no_utf8": (HEADER.encode() + b"\xff\xfe" + ok_line.encode(), "cookies_invalid"),
        "nulo": (HEADER.encode() + ok_line.encode() + b"\x00", "cookies_invalid"),
        "linea_rota": (HEADER.encode() + ok_line.encode() + b".youtube.com\tTRUE\t/\n", "cookies_invalid"),
        "bandera_mala": (HEADER.encode() + b".youtube.com\tSI\t/\tTRUE\t99\tSAPISID\tvalorvalor1\n", "cookies_invalid"),
        "ruta_mala": (HEADER.encode() + b".youtube.com\tTRUE\tx\tTRUE\t99\tSAPISID\tvalorvalor1\n", "cookies_invalid"),
        "vencimiento_malo": (HEADER.encode() + b".youtube.com\tTRUE\t/\tTRUE\tmaana\tSAPISID\tvalorvalor1\n", "cookies_invalid"),
        "control_en_valor": (HEADER.encode() + b".youtube.com\tTRUE\t/\tTRUE\t99\tSAPISID\tval\x07or\n", "cookies_invalid"),
        "control_en_nombre": (HEADER.encode() + b".youtube.com\tTRUE\t/\tTRUE\t99\tSAP\x01ISID\tvalor\n", "cookies_invalid"),
        "sin_sesion": (export(secret=secret).replace(b"SAPISID", b"OTRA"), "cookies_no_session"),
        "notyoutube": (HEADER.encode() + _line(".notyoutube.com", "SAPISID", secret, FUTURE).encode(), "cookies_no_session"),
        "subdominio_falso": (HEADER.encode() + _line("youtube.com.malo.example", "SAPISID", secret, FUTURE).encode(), "cookies_no_session"),
        "vencidas": (export(secret=secret, expires=int(time.time()) - HOUR), "cookies_expired"),
    }


@pytest.mark.parametrize("case", list(_bad_cases("x")))
def test_a3_rechazo_y_el_anterior_queda_identico(client_for, cookies, store, secret, case, caplog):
    raw, code = _bad_cases(secret)[case]
    caplog.set_level(logging.DEBUG)
    client = client_for(cookies)
    assert client.put("/api/cookies", content=export(secret="PRIMERO" + secret), headers=OK).status_code == 200
    before = sha(store / APP_FILE)
    response = client.put("/api/cookies", content=raw, headers=OK)
    assert response.status_code == 422 and response.json()["error"]["code"] == code
    assert sha(store / APP_FILE) == before
    assert cookies.status == "active"
    assert secret not in response.text and secret not in caplog.text
    assert [p.name for p in store.iterdir() if p.name != cookie_store.STORE_LOCK] == [APP_FILE]


def test_a3_mas_de_1_mib_se_rechaza_con_invalid_request(client_for, cookies, store, secret):
    client = client_for(cookies)
    assert client.put("/api/cookies", content=export(secret=secret), headers=OK).status_code == 200
    before = sha(store / APP_FILE)
    big = HEADER.encode() + b"#" + b"x" * cookie_store.MAX_BYTES + b"\n"
    response = client.put("/api/cookies", content=big, headers=OK)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"
    assert sha(store / APP_FILE) == before
    with pytest.raises(CookieError) as info:  # y el analizador lo repite aunque la cabecera mienta
        parse_upload(big)
    assert info.value.code == "invalid_request"


def test_exactamente_1_mib_cabe(cookies):
    raw = export(secret="valorsesion1")
    pad = cookie_store.MAX_BYTES - len(raw) - 2
    padded = raw + b"#" + b"x" * pad + b"\n"
    assert len(padded) == cookie_store.MAX_BYTES
    assert parse_upload(padded).ignored == 0


# -- A4: nada devuelve valor, nombre del archivo ni ruta ------------------------------------

def test_a4_ninguna_respuesta_cita_valor_nombre_ni_ruta(client_for, cookies, store, secret, caplog):
    caplog.set_level(logging.DEBUG)
    client = client_for(cookies)
    bodies = [client.get("/api/integrations").text]
    bodies.append(client.put("/api/cookies", content=export(secret=secret, foreign="OTRO" + secret), headers=OK).text)
    bodies.append(client.put("/api/cookies", content=b"basura " + secret.encode(), headers=OK).text)
    bodies.append(client.put("/api/cookies", content=export(secret=secret, expires=1), headers=OK).text)
    bodies.append(client.get("/api/integrations").text)
    bodies.append(client.delete("/api/cookies", headers={"Origin": ORIGIN}).text)
    with client.stream("GET", "/api/cookies") as other:  # GET no existe: nunca devuelve el contenido
        assert other.status_code in (404, 405)
        bodies.append(other.read().decode())
    bodies.append(caplog.text)
    for body in bodies:
        assert secret not in body
        assert APP_FILE not in body and str(store) not in body and "privado" not in body.replace("privado/", "")


def test_a4_los_errores_de_validacion_no_repiten_lo_recibido(client_for, cookies, secret):
    client = client_for(cookies)
    response = client.put("/api/cookies", content=("x" * 20 + secret).encode(), headers=OK)
    assert response.status_code == 422 and secret not in response.text
    # Las rutas JSON sí pasan por el manejador de validación; ésta no acepta JSON.
    json_try = client.put("/api/cookies", json={"cookies": secret}, headers={"Origin": ORIGIN})
    assert json_try.status_code == 415 and secret not in json_try.text


def test_a4_mensajes_de_login_ya_no_citan_la_variable():
    assert "Ajustes" in cookie_store.LOGIN_MISSING and "MUSICA_COOKIES" not in cookie_store.LOGIN_MISSING


# -- A5: Origin y tipo de contenido -----------------------------------------------------------

@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_a5_sin_origin_o_con_origin_ajeno_o_otra_web_es_403(client_for, cookies, secret, method):
    client = client_for(cookies)
    kwargs = {"content": export(secret=secret)} if method == "PUT" else {}
    typed = {"Content-Type": "application/octet-stream"}
    for headers in (
        typed,  # sin Origin
        {**typed, "Origin": "http://evil.example"},
        {**typed, "Origin": "http://127.0.0.1:8785"},
        {**typed, "Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
        {**typed, "Origin": ORIGIN, "Sec-Fetch-Site": "same-site"},
    ):
        response = client.request(method, "/api/cookies", headers=headers, **kwargs)
        assert response.status_code == 403, headers
    assert cookies.status == "unset"


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_a5_sec_fetch_site_same_origin_no_sustituye_al_origin(client_for, cookies, secret, method):
    """Sin Origin es 403 siempre, aunque venga Sec-Fetch-Site: same-origin (F1)."""
    client = client_for(cookies)
    kwargs = {"content": export(secret=secret)} if method == "PUT" else {}
    typed = {"Content-Type": "application/octet-stream"}
    for headers in (
        {**typed, "Sec-Fetch-Site": "same-origin"},
        {**typed, "Origin": "http://evil.example", "Sec-Fetch-Site": "same-origin"},
        {**typed, "Origin": "null"},
        {**typed, "Origin": "null", "Sec-Fetch-Site": "none"},
        {**typed, "Origin": "null", "Sec-Fetch-Site": "cross-site"},
    ):
        response = client.request(method, "/api/cookies", headers=headers, **kwargs)
        assert response.status_code == 403, headers
    assert cookies.status == "unset"


def test_a5_origin_null_con_same_origin_es_la_propia_app_de_firefox(client_for, cookies, secret):
    client = client_for(cookies)
    headers = {"Origin": "null", "Sec-Fetch-Site": "same-origin"}
    put = client.put(
        "/api/cookies", content=export(secret=secret),
        headers={**headers, "Content-Type": "application/octet-stream"},
    )
    assert put.status_code == 200
    assert client.delete("/api/cookies", headers=headers).status_code == 200


def test_a5_tipo_exacto_sin_sufijos_ni_parametros_raros(client_for, cookies, secret):
    client = client_for(cookies)
    raw = export(secret=secret)
    for ctype in ("application/octet-stream-x", "application/octet-streamx", "xapplication/octet-stream"):
        response = client.put("/api/cookies", content=raw, headers={"Origin": ORIGIN, "Content-Type": ctype})
        assert response.status_code == 415, ctype
    assert cookies.status == "unset"
    for ctype in ("Application/Octet-Stream", "application/octet-stream; charset=binary"):
        response = client.put("/api/cookies", content=raw, headers={"Origin": ORIGIN, "Content-Type": ctype})
        assert response.status_code == 200, ctype


@pytest.mark.parametrize("kind", ["text", "json", "multipart", "form", "none"])
def test_a5_otros_tipos_en_put_son_415(client_for, cookies, secret, kind):
    client = client_for(cookies)
    raw = export(secret=secret)
    if kind == "text":
        response = client.put("/api/cookies", content=raw, headers={"Origin": ORIGIN, "Content-Type": "text/plain"})
    elif kind == "json":
        response = client.put("/api/cookies", json={"a": 1}, headers={"Origin": ORIGIN})
    elif kind == "multipart":
        response = client.put("/api/cookies", files={"f": ("c.txt", raw)}, headers={"Origin": ORIGIN})
    elif kind == "form":
        response = client.put("/api/cookies", data={"a": "1"}, headers={"Origin": ORIGIN})
    else:
        response = client.put("/api/cookies", content=raw, headers={"Origin": ORIGIN, "Content-Type": ""})
    assert response.status_code == 415
    assert cookies.status == "unset"


def test_a5_sin_content_length_411_y_no_hay_cors(client_for, cookies):
    client = client_for(cookies)
    response = client.put("/api/cookies", content=iter([b"abc"]), headers=OK)
    assert response.status_code == 411
    pre = client.options("/api/cookies", headers={"Origin": "http://evil.example",
                                                  "Access-Control-Request-Method": "PUT"})
    assert "access-control-allow-origin" not in pre.headers


def test_respuestas_con_no_store_y_corp(client_for, cookies, secret):
    client = client_for(cookies)
    responses = [
        client.get("/api/integrations"),
        client.put("/api/cookies", content=export(secret=secret), headers=OK),
        client.put("/api/cookies", content=b"mal", headers=OK),  # también los errores
        client.put("/api/cookies", content=b"mal", headers={"Content-Type": "text/plain", "Origin": ORIGIN}),
        client.delete("/api/cookies", headers={"Origin": ORIGIN}),
        client.delete("/api/cookies"),  # 403
    ]
    for response in responses:
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["cross-origin-resource-policy"] == "same-origin"


def test_el_service_worker_no_toca_la_api():
    sw = Path(__file__).resolve().parents[2] / "frontend" / "public" / "sw.js"
    assert "pathname.startsWith('/api/')) return;" in sw.read_text()


# -- A6: permisos y persistencia -------------------------------------------------------------------

@POSIX
@pytest.mark.parametrize("umask", [0o000, 0o022, 0o077])
def test_a6_carpeta_0700_y_archivo_0600_con_cualquier_umask(cookies, store, secret, umask):
    old = os.umask(umask)
    try:
        cookies.save(export(secret=secret))
        cookies.save(export(secret="OTRO" + secret))  # reemplazar conserva los permisos
    finally:
        os.umask(old)
    assert stat.S_IMODE(store.stat().st_mode) == 0o700
    assert stat.S_IMODE((store / APP_FILE).stat().st_mode) == 0o600


@POSIX
def test_a6_una_carpeta_con_permisos_laxos_se_corrige(tmp_path, secret):
    store = tmp_path / "p"
    store.mkdir(mode=0o755)
    store.chmod(0o755)
    Cookies(None, store_dir=store).save(export(secret=secret))
    assert stat.S_IMODE(store.stat().st_mode) == 0o700


@POSIX
def test_a6_volumen_de_otro_usuario_con_1777_el_proceso_crea_su_carpeta(tmp_path, secret):
    """Como /config del Docker: 1777; la app crea ``privado`` con SU usuario, sea el que sea."""
    root = tmp_path / "config"
    root.mkdir()
    root.chmod(0o1777)
    cookies = Cookies(None, store_dir=root / "privado")
    assert cookies.can_save is True
    cookies.save(export(secret=secret))
    info = (root / "privado").stat()
    assert info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700


def test_a6_sobrevive_a_recrear_el_contenedor(store, tmp_path, secret):
    first = Cookies(None, store_dir=store, tmp_dir=tmp_path / "a")
    first.save(export(secret=secret))
    second = Cookies(None, store_dir=store, tmp_dir=tmp_path / "b")  # proceso nuevo, mismo volumen
    assert second.status == "active" and second.source == "app"
    second.cleanup_orphans()
    assert second.status == "active"


@POSIX
def test_can_save_es_falso_sin_permiso_o_si_la_carpeta_es_un_enlace(tmp_path, secret):
    assert Cookies(None).can_save is False and Cookies(None).state()["can_save"] is False
    locked = tmp_path / "ro"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        if os.access(locked, os.W_OK):
            pytest.skip("se ejecuta como root")
        denied = Cookies(None, store_dir=locked / "privado")
        assert denied.can_save is False
        with pytest.raises(NotSaved):
            denied.save(export(secret=secret))
    finally:
        locked.chmod(0o700)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "enlace"
    link.symlink_to(real)
    assert Cookies(None, store_dir=link).can_save is False
    with pytest.raises(NotSaved):
        Cookies(None, store_dir=link).save(export(secret=secret))
    assert list(real.iterdir()) == []


@POSIX
def test_una_carpeta_superior_que_es_enlace_si_vale(tmp_path, secret):
    real = tmp_path / "dotfiles"
    real.mkdir()
    (tmp_path / "config").symlink_to(real)
    jar = Cookies(None, store_dir=tmp_path / "config" / "md-time" / "privado")
    assert jar.can_save is True
    jar.save(export(secret=secret))
    assert (real / "md-time" / "privado" / APP_FILE).is_file()


# -- A7: el archivo de MUSICA_COOKIES no se toca -----------------------------------------------------

def test_a7_el_archivo_de_env_conserva_hash_y_fecha(client_for, tmp_path, store, secret):
    env_file = tmp_path / "externo" / "mis-cookies.txt"
    env_file.parent.mkdir()
    write_cookies(env_file, "ENV" + secret)
    before = sha(env_file)
    jar = Cookies(env_file, store_dir=store, tmp_dir=tmp_path / "datos" / "tmp")
    client = client_for(jar)
    first = client.get("/api/integrations").json()["cookies"]
    assert first["source"] == "env" and first["status"] == "active" and first["can_save"] is True
    assert client.put("/api/cookies", content=export(secret=secret), headers=OK).json()["cookies"]["source"] == "app"
    assert sha(env_file) == before
    time.sleep(0.01)
    assert client.put("/api/cookies", content=export(secret="NUEVO" + secret), headers=OK).status_code == 200
    assert sha(env_file) == before
    removed = client.delete("/api/cookies", headers={"Origin": ORIGIN}).json()["cookies"]
    assert removed["source"] == "env" and removed["status"] == "active"
    assert sha(env_file) == before and env_file.is_file()


def test_prioridad_app_sobre_env_y_vuelta_a_env_solo_al_quitar(tmp_path, store, secret):
    env_file = tmp_path / "e.txt"
    write_cookies(env_file, "ENV" + secret)
    jar = Cookies(env_file, store_dir=store, tmp_dir=tmp_path / "t")
    jar.save(export(secret=secret))
    with jar.temp_copy() as copy:
        text = copy.read_text()
    assert secret in text and "ENV" + secret not in text
    jar.remove()
    with jar.temp_copy() as copy:
        assert "ENV" + secret in copy.read_text()


@pytest.mark.parametrize("estado", ["invalid", "expired", "rejected"])
def test_un_archivo_de_la_app_malo_no_pasa_en_silencio_a_env(tmp_path, store, secret, estado):
    env_file = tmp_path / "e.txt"
    write_cookies(env_file, "ENV" + secret)
    jar = Cookies(env_file, store_dir=store, tmp_dir=tmp_path / "t")
    jar.save(export(secret=secret))
    app_file = store / APP_FILE
    time.sleep(0.01)
    if estado == "invalid":
        app_file.write_text("basura")
    elif estado == "expired":
        app_file.write_text(HEADER + _line(".youtube.com", "SAPISID", secret, int(time.time()) - HOUR))
    else:
        jar.logger().warning("The provided YouTube account cookies are no longer valid")
    assert jar.status == estado and jar.source == "app" and not jar.usable
    with pytest.raises(RuntimeError):
        with jar.temp_copy():
            pass
    jar.remove()  # solo «Quitar» vuelve a .env
    assert jar.source == "env" and jar.status == "active"


# -- enlaces simbólicos ----------------------------------------------------------------------------------

@POSIX
def test_no_se_escribe_sobre_un_enlace_ni_se_sigue_al_leer(store, tmp_path, secret):
    victim = tmp_path / "victima.txt"
    victim.write_text("original")
    store.mkdir(parents=True)
    (store / APP_FILE).symlink_to(victim)
    jar = Cookies(None, store_dir=store, tmp_dir=tmp_path / "t")
    assert jar.source == "app" and jar.status == "invalid"
    with pytest.raises(NotSaved):
        jar.save(export(secret=secret))
    assert victim.read_text() == "original"
    jar.remove()  # quitar el enlace no toca el destino
    assert victim.read_text() == "original" and not os.path.lexists(store / APP_FILE)
    jar.save(export(secret=secret))
    assert jar.status == "active"


@POSIX
def test_un_enlace_a_cookies_validas_no_se_lee(store, tmp_path, secret):
    target = tmp_path / "buenas.txt"
    write_cookies(target, secret)
    store.mkdir(parents=True)
    (store / APP_FILE).symlink_to(target)
    assert Cookies(None, store_dir=store).status == "invalid"


# -- fallos de disco y concurrencia -----------------------------------------------------------------------

def test_disco_lleno_conserva_el_anterior_y_no_deja_temporales(client_for, cookies, store, secret, monkeypatch):
    client = client_for(cookies)
    assert client.put("/api/cookies", content=export(secret=secret), headers=OK).status_code == 200
    before = sha(store / APP_FILE)

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(cookie_store.os, "fsync", full)
    response = client.put("/api/cookies", content=export(secret="OTRO" + secret), headers=OK)
    assert response.status_code == 500 and response.json()["error"]["code"] == "cookies_not_saved"
    assert secret not in response.text and str(store) not in response.text
    monkeypatch.undo()
    assert sha(store / APP_FILE) == before and cookies.status == "active"
    assert [p.name for p in store.iterdir() if p.name != cookie_store.STORE_LOCK] == [APP_FILE]


def test_fallo_al_reemplazar_conserva_el_anterior(cookies, store, secret, monkeypatch):
    cookies.save(export(secret=secret))
    before = sha(store / APP_FILE)

    def boom(src, dst):
        raise PermissionError("denegado")

    monkeypatch.setattr(cookie_store.os, "replace", boom)
    with pytest.raises(NotSaved):
        cookies.save(export(secret="OTRO" + secret))
    monkeypatch.undo()
    assert sha(store / APP_FILE) == before
    assert not list(store.glob(f"{cookie_store.TMP_PREFIX}*"))


def test_dos_subidas_a_la_vez_dejan_un_archivo_completo(cookies, store, secret):
    barrier = threading.Barrier(8)
    errors: list[Exception] = []

    def upload(n: int) -> None:
        barrier.wait()
        try:
            cookies.save(export(secret=f"HILO{n}-" + secret))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=upload, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert not errors
    text = (store / APP_FILE).read_text()
    assert sum(f"HILO{n}-" in text for n in range(8)) == 1  # una sola, no mezcladas
    assert cookies.status == "active"
    assert [p.name for p in store.iterdir() if p.name != cookie_store.STORE_LOCK] == [APP_FILE]


def test_guardar_funciona_con_el_bloqueo_de_windows(cookies, store, secret, lock_backend):
    cookies.save(export(secret=secret))
    cookies.remove()
    assert cookies.status == "unset" and not (store / APP_FILE).exists()


def test_el_arranque_limpia_solo_temporales_propios(cookies, store, secret):
    cookies.save(export(secret=secret))
    stale = store / f"{cookie_store.TMP_PREFIX}{uuid.uuid4().hex}.tmp"
    stale.write_text("a medias")
    foreign = store / "otro-archivo.tmp"
    foreign.write_text("no es mío")
    cookies.cleanup_orphans()
    assert not stale.exists() and foreign.exists() and (store / APP_FILE).is_file()


# -- quitar, sin reiniciar y usos en curso -----------------------------------------------------------------

def test_quitar_sin_nada_es_200_y_no_crea_la_carpeta(client_for, cookies, store):
    client = client_for(cookies)
    response = client.delete("/api/cookies", headers={"Origin": ORIGIN})
    assert response.status_code == 200 and response.json()["cookies"]["status"] == "unset"
    assert not store.exists()
    assert client.delete("/api/cookies", headers={"Origin": ORIGIN}).status_code == 200


def test_quitar_borra_el_archivo_de_la_app(client_for, cookies, store, secret):
    client = client_for(cookies)
    client.put("/api/cookies", content=export(secret=secret), headers=OK)
    assert (store / APP_FILE).is_file()
    body = client.delete("/api/cookies", headers={"Origin": ORIGIN}).json()["cookies"]
    assert body["status"] == "unset" and body["source"] == "none"
    assert not (store / APP_FILE).exists()


def test_quitar_o_reemplazar_durante_una_descarga_no_la_rompe(cookies, secret):
    cookies.save(export(secret="VIEJO" + secret))
    with cookies.temp_copy() as copy:
        cookies.save(export(secret="NUEVO" + secret))
        assert "VIEJO" + secret in copy.read_text()  # esa descarga termina con su copia
        cookies.remove()
        assert copy.exists()
    assert not copy.exists() and cookies.status == "unset"
    cookies.save(export(secret="NUEVO" + secret))
    with cookies.temp_copy() as again:
        assert "NUEVO" + secret in again.read_text()


def test_el_archivo_desaparece_justo_al_empezar_es_sin_cookies_no_error_interno(
    cookies, store, secret, tmp_path, monkeypatch
):
    cookies.save(export(secret=secret))
    real_read = cookie_store._read_signed

    def vanish(source, path):
        path.unlink()  # justo entre comprobar que sirven y abrir
        return real_read(source, path)

    monkeypatch.setattr(cookie_store, "_read_signed", vanish)
    with pytest.raises(CookiesUnavailable) as info:
        with downloads._with_cookies(downloads.analyze_options(False), cookies, True):
            pass
    error = downloads.map_ytdlp_error(info.value)
    assert error.status_code == 502 and "Ajustes" in error.message
    assert str(store) not in error.message and APP_FILE not in error.message and secret not in error.message
    assert list((tmp_path / "datos" / "tmp").glob("cookies-*")) == []
    assert cookies.status == "unset"  # y de ahí en adelante, simplemente sin cookies


def test_rechazo_tardio_de_las_cookies_viejas_no_marca_las_nuevas(cookies, secret):
    cookies.save(export(secret="VIEJO" + secret))
    with cookies.temp_copy():
        quiet = cookies.logger()  # lo que usa la descarga en curso
        time.sleep(0.01)
        cookies.save(export(secret="NUEVO" + secret))
        quiet.warning("WARNING: The provided YouTube account cookies are no longer valid.")
    assert cookies.status == "active"
    cookies.logger().warning("Your cookies are no longer valid")  # uno actual sí cuenta
    assert cookies.status == "rejected"


def test_reemplazar_limpia_el_rechazo(cookies, secret):
    cookies.save(export(secret="VIEJO" + secret))
    cookies.logger().warning("cookies are no longer valid")
    assert cookies.status == "rejected"
    time.sleep(0.01)
    cookies.save(export(secret="NUEVO" + secret))
    assert cookies.status == "active"


def test_los_valores_reemplazados_o_quitados_se_siguen_tapando(cookies, secret):
    old = "VIEJO" + secret
    cookies.save(export(secret=old))
    cookies.save(export(secret="NUEVO" + secret))
    assert old not in cookie_store.redact(f"error con {old}")
    assert ("NUEVO" + secret) not in cookie_store.redact(f"error con NUEVO{secret}")
    cookies.remove()
    assert ("NUEVO" + secret) not in cookie_store.redact(f"error con NUEVO{secret}")
    assert cookie_store.redact("Video unavailable") == "Video unavailable"


def test_el_estado_no_tiene_ruta_ni_nombres(cookies, secret, store):
    cookies.save(export(secret=secret))
    state = str(cookies.state())
    assert str(store) not in state and APP_FILE not in state and secret not in state


def test_un_error_de_yt_dlp_con_la_ruta_de_la_app_sale_limpio(cookies, store, secret):
    cookies.save(export(secret=secret))
    exc = DownloadError(f"ERROR: failed to load cookies from {store / APP_FILE}: {secret}")
    error = downloads.map_ytdlp_error(exc)
    assert str(store) not in error.message and APP_FILE not in error.message and secret not in error.message

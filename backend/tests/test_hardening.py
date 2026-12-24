"""Regresiones de los informes de seguridad (H1-H12) y de verificación (2-6).

Los servidores son locales. Como el filtro bloquea loopback, las pruebas permiten
solo el puerto del servidor "público" y dejan el "interno" bloqueado.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import downloads, media, netguard, safety
from app.jobs import ItemSpec
from app.main import create_app
from app.safety import ApiError, SafetyError
from yt_dlp.utils import DownloadCancelled

from conftest import make_audio, make_video, requires_ffmpeg, run_ffmpeg, wait_job


class _Never:
    def is_set(self) -> bool:
        return False


class Server:
    """``routes``: ruta -> (estado, cabeceras, cuerpo). Guarda lo que le piden."""

    def __init__(self) -> None:
        self.routes: dict = {}
        self.hits: list[str] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                server.hits.append(self.path)
                status, headers, body = server.routes.get(self.path, (404, {}, b""))
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()  # HTTP/1.0: sin Content-Length si no se pone
                if self.command == "GET":
                    self.wfile.write(body)

            do_HEAD = do_GET

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def servers(monkeypatch):
    public, internal = Server(), Server()
    monkeypatch.setattr(
        netguard, "address_allowed",
        lambda host, port: port == public.port or netguard.is_public_ip(host),
    )
    yield public, internal
    public.close()
    internal.close()


def _download(tmp_path: Path, url: str, mode: str = "audio"):
    downloader = downloads.make_downloader(tmp_path)
    spec = ItemSpec(job_id="job", item_id=1, url=url, title="X", mode=mode)
    return downloader(spec, lambda **kw: None, _Never(), lambda *a: None)


# -- H1: texto de la URL ----------------------------------------------------

@pytest.mark.parametrize(
    "host",
    ["2130706433", "127.1", "0x7f000001", "0177.0.0.1", "0", "localhost.", "127.0.0.1.",
     "100.64.0.1", "[::ffff:127.0.0.1]", "１２７.0.0.1", "127。0。0。1", "%31%32%37.0.0.1"],
)
def test_h1_formas_alternativas_de_ip_local_se_rechazan(host):
    with pytest.raises(ApiError) as error:
        safety.validate_url(f"http://{host}/x")
    assert error.value.code == "invalid_url"


def test_h1_una_ip_publica_y_un_nombre_con_numeros_pasan():
    for url in ("http://93.184.216.34/a", "https://1.example.com/a", "https://youtu.be/abc%20d"):
        assert safety.validate_url(url) == url


# -- H2: filtro al conectar -------------------------------------------------

def test_h2_redireccion_a_direccion_interna_no_llega(servers):
    public, internal = servers
    public.routes["/r"] = (302, {"Location": internal.url("/secreto")}, b"")
    with pytest.raises(ApiError) as error:
        downloads.analyze_url(public.url("/r"), False)
    assert error.value.code == "invalid_url"
    assert str(internal.port) not in error.value.message
    assert public.hits and not internal.hits


def test_h2_un_nombre_dns_que_apunta_a_loopback_no_llega(servers, monkeypatch):
    _, internal = servers
    real = socket.getaddrinfo
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda host, *args, **kw: real("127.0.0.1" if host == "cdn.example" else host, *args, **kw),
    )
    with pytest.raises(ApiError) as error:
        downloads.analyze_url(f"http://cdn.example:{internal.port}/x", False)
    assert error.value.code == "invalid_url"
    assert not internal.hits


@requires_ffmpeg
def test_h2_fragmentos_hls_a_direccion_interna_no_llegan(servers, tmp_path):
    public, internal = servers
    playlist = (
        "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n"
        f"#EXTINF:2,\n{internal.url('/seg.ts')}\n#EXT-X-ENDLIST\n"
    ).encode()
    public.routes["/a.m3u8"] = (200, {"Content-Type": "application/vnd.apple.mpegurl"}, playlist)
    with pytest.raises(ApiError) as error:
        _download(tmp_path, public.url("/a.m3u8"))
    assert error.value.code == "invalid_url"
    assert not internal.hits


@requires_ffmpeg
def test_h2_descarga_completa_por_el_servidor_permitido(servers, tmp_path):
    public, _ = servers
    body = make_audio(tmp_path / "s.m4a").read_bytes()
    public.routes["/a.m4a"] = (200, {"Content-Type": "audio/mp4", "Content-Length": str(len(body))}, body)
    result = _download(tmp_path, public.url("/a.m4a"))
    assert result.media.path.suffix == ".m4a" and result.media.acodec == "aac"


@requires_ffmpeg
def test_h2_hls_permitido_se_descarga_y_queda_sin_mpegts(servers, tmp_path):
    public, _ = servers
    segment = tmp_path / "seg.ts"
    run_ffmpeg("-f", "lavfi", "-i", "sine=duration=1", "-c:a", "aac", "-f", "mpegts", str(segment))
    public.routes["/seg.ts"] = (200, {"Content-Type": "video/mp2t"}, segment.read_bytes())
    playlist = (
        "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXTINF:1,\nseg.ts\n#EXT-X-ENDLIST\n"
    ).encode()
    public.routes["/a.m3u8"] = (200, {"Content-Type": "application/vnd.apple.mpegurl"}, playlist)
    result = _download(tmp_path, public.url("/a.m3u8"))
    assert result.media.path.suffix == ".m4a"


def test_h2_no_afecta_a_otros_hilos_ni_fuera_del_bloque():
    server = Server()
    try:
        address = ("127.0.0.1", server.port)
        errors: list = []

        def other_thread():
            try:
                socket.create_connection(address, timeout=5).close()
            except OSError as exc:
                errors.append(exc)

        with netguard.guard():
            with pytest.raises(netguard.BlockedAddress):
                socket.create_connection(address, timeout=5)
            worker = threading.Thread(target=other_thread)
            worker.start()
            worker.join()
        socket.create_connection(address, timeout=5).close()
        assert errors == []
    finally:
        server.close()


@pytest.mark.parametrize(
    "command",
    [["ffmpeg", "-i", "http://10.0.0.1/a"], ["rtmpdump", "-r", "x"], "ffmpeg.exe -i rtsp://10.0.0.1/a"],
)
def test_h2_h6_ningun_programa_externo_recibe_urls(command):
    with pytest.raises(netguard.BlockedAddress):
        netguard._check_command(command)
    netguard._check_command(["ffmpeg", "-i", "file:/tmp/a.mp4"])


@pytest.mark.parametrize("ip", ["10.0.0.1", "169.254.169.254", "::1", "fe80::1%eth0",
                                "64:ff9b::7f00:1", "2002:7f00:1::", "224.0.0.1", "nombre"])
def test_h2_direcciones_no_publicas(ip):
    assert not netguard.is_public_ip(ip)
    assert netguard.is_public_ip("8.8.8.8")


def test_h2_curl_cffi_y_proxy_quedan_fuera():
    assert downloads.analyze_options()["proxy"] == ""
    with downloads._youtube_dl(downloads.analyze_options()) as ydl:
        assert set(ydl._request_director.handlers) <= {"Urllib", "Requests", "Websockets"}


# -- H3: límites de disco ---------------------------------------------------

@pytest.mark.parametrize(
    "info", [{"is_live": True}, {"live_status": "is_upcoming"}, {"duration": 13 * 3600}]
)
def test_h3_directos_y_videos_eternos_se_rechazan_antes_de_bajar(info):
    with pytest.raises(SafetyError):
        downloads._check_info(info)


@requires_ffmpeg
def test_h3_descarga_sin_content_length_se_corta(servers, tmp_path, monkeypatch):
    public, _ = servers
    monkeypatch.setattr(downloads, "MAX_FILESIZE", 100_000)
    public.routes["/a.m4a"] = (200, {"Content-Type": "audio/mp4"}, b"x" * 1_000_000)
    with pytest.raises(SafetyError, match="supera"):
        _download(tmp_path, public.url("/a.m4a"))


def test_h3_sin_espacio_libre_no_se_descarga(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "MIN_FREE_BYTES", 10**18)
    with pytest.raises(SafetyError, match="espacio"):
        downloads._check_free_space(tmp_path, {})


def test_h3_al_arrancar_se_vacia_tmp(tmp_path):
    leftover = tmp_path / "tmp" / "job" / "1.part"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"x")
    with TestClient(create_app(data_dir=tmp_path), base_url="http://127.0.0.1:8765"):
        assert list((tmp_path / "tmp").iterdir()) == []


# -- H4, H5, H9, H10: archivos ----------------------------------------------

@requires_ffmpeg
def test_h4_mpegts_y_concat_disfrazados_se_rechazan(tmp_path):
    ts = tmp_path / "x.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "sine=duration=1", "-c:a", "mp2", "-f", "mpegts", str(ts))
    concat = tmp_path / "y.mp4"
    concat.write_text("ffconcat version 1.0\nfile z.wav\n")
    make_audio(tmp_path / "z.m4a")
    for path in (ts, concat):
        with pytest.raises(SafetyError):
            safety.inspect_media(path, "audio")
        with pytest.raises(media.MediaError):
            media.probe(path)


@requires_ffmpeg
def test_h5_yt_dlp_no_toca_miniatura_ni_audio_y_limita_sus_entradas(tmp_path):
    options = downloads.download_options(tmp_path, 1, "audio")
    assert options["writethumbnail"] is False
    assert options["postprocessors"] == []
    args = options["postprocessor_args"]["ffmpeg_i"]
    assert "-protocol_whitelist" in args and "hls" not in args[-1].split(",")
    bad = tmp_path / "1.mp4"
    bad.write_text("ffconcat version 1.0\nfile z.wav\n")
    with pytest.raises(SafetyError):
        downloads._check_raw_file(bad)


def test_h5_miniatura_falsa_supera_el_tope_mientras_se_lee(tmp_path, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"x" * (safety.MAX_COVER_BYTES + 1)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    monkeypatch.setattr(downloads.netguard, "address_allowed", lambda *_args: True)
    monkeypatch.setattr(downloads.safety, "http_url", lambda value: value)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(SafetyError, match="supera 5 MB"):
            downloads._download_thumbnail(
                f"http://127.0.0.1:{server.server_port}/cover.jpg",
                tmp_path / "cover.jpg",
                threading.Event(),
            )
    finally:
        server.shutdown()
        thread.join()


def test_h5_miniatura_respeta_cancelacion_y_no_sigue_redirecciones_no_validas():
    import threading

    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(DownloadCancelled):
        downloads._download_thumbnail(
            "https://example.com/cover.jpg",
            Path("cover.jpg"),
            cancelled,
        )

    with pytest.raises(SafetyError, match="redirección"):
        downloads._ThumbnailRedirect().redirect_request(
            None, None, 302, "", {}, "file:///tmp/cover.jpg"
        )


def test_h6_solo_protocolos_http_y_manifiestos():
    import yt_dlp

    formats = [
        {"format_id": name, "url": f"{name}://x/a", "protocol": name, "ext": "m4a", "vcodec": "none"}
        for name in ("https", "rtmp", "rtsp", "f4m", "ism", "mms")
    ]
    with yt_dlp.YoutubeDL({"quiet": True}) as ydl:
        selector = ydl.build_format_selector(downloads.AUDIO_FORMAT)
        chosen = list(selector({"formats": formats, "has_merged_format": False,
                                "incomplete_formats": True}))
    assert [f["format_id"] for f in chosen] == ["https"]


def test_h7_una_playlist_como_elemento_falla():
    with pytest.raises(SafetyError, match="lista"):
        downloads._check_info({"_type": "playlist", "entries": []})
    assert downloads.download_options(Path("."), 1, "audio")["extract_flat"] == "in_playlist"


def test_h8_cuerpo_chunked_da_411(client):
    response = client.post(
        "/api/analyze", content=iter([b'{"url":', b'"x"}']),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 411
    assert response.json()["error"]["code"] == "length_required"


@requires_ffmpeg
def test_h9_la_portada_incrustada_no_se_toma_como_video(tmp_path):
    cover = tmp_path / "c.jpg"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", str(cover))
    source = tmp_path / "solo_portada.mp4"
    run_ffmpeg(
        "-i", str(make_audio(tmp_path / "a.m4a")), "-i", str(cover), "-map", "0:a", "-map", "1:v",
        "-c", "copy", "-disposition:v:0", "attached_pic", str(source),
    )
    with pytest.raises(SafetyError, match="reempaquetar"):
        safety.repack_media(source, tmp_path / "limpio.mp4", "video")


@requires_ffmpeg
def test_h10_miniatura_gigante_se_rechaza(tmp_path):
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    bomb = tmp_path / "bomba.png"
    bomb.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 30000, 30000, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00" * 100)) + chunk(b"IEND", b"")
    )
    with pytest.raises(SafetyError):
        safety.convert_thumbnail(bomb, tmp_path / "o.jpg")
    assert not (tmp_path / "o.jpg").exists()


# -- H11, H12 ---------------------------------------------------------------

def test_h11_nombres(tmp_path):
    name = safety.sanitize_file_name("😀" * 120)
    assert len(name.encode("utf-8")) <= 200
    (tmp_path / f"{name} (99).webm").touch()
    for reserved in ("COM¹", "com².mp3", "LPT³"):
        assert safety.sanitize_file_name(reserved).startswith("_")
    assert safety.sanitize_file_name("foto‮gpj.exe") == "fotogpj.exe"


def test_h12_solo_urls_http_llegan_al_frontend(client):
    info = {"webpage_url": "javascript:alert(1)", "thumbnail": "data:text/html,x", "id": "1"}
    payload = downloads._video_payload(info, "https://example.com/v", None)
    assert payload["url"] == "https://example.com/v" and payload["thumbnail"] is None
    entry = downloads._entry_payload({"url": "javascript:x", "title": "a"}, 1, "x", None)
    assert entry["url"] is None and entry["available"] is False


def test_h12_el_html_lleva_csp(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>x</p>")
    client = TestClient(create_app(dist_dir=dist, data_dir=tmp_path), base_url="http://localhost:8765")
    assert "default-src 'self'" in client.get("/").headers["content-security-policy"]


# -- informe de verificación 2 a 6 ------------------------------------------

def test_v2_cancelar_justo_al_terminar_la_descarga_no_guarda_la_pista(client):
    ctx = client.app.state.ctx
    original = ctx.jobs.downloader

    def cancel_on_return(spec, report, cancel, find_existing):
        result = original(spec, report, cancel, find_existing)
        ctx.jobs.cancel(spec.job_id)
        return result

    ctx.jobs.downloader = cancel_on_return
    response = client.post(
        "/api/downloads", json={"mode": "audio", "items": [{"url": "https://example.com/a"}]}
    )
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "cancelled" and job["items"][0]["status"] == "cancelled"
    assert client.get("/api/tracks").json() == []


def test_v3_el_sse_manda_ping(tmp_path, monkeypatch):
    """FastAPI lo hace solo; se comprueba con un servidor real y un intervalo corto."""
    import fastapi.routing
    import uvicorn

    monkeypatch.setattr(fastapi.routing, "_PING_INTERVAL", 0.1)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        create_app(data_dir=tmp_path), port=port, log_level="error", timeout_graceful_shutdown=1,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
            client.sendall(b"GET /api/events HTTP/1.1\r\nHost: localhost\r\n\r\n")
            data = b""
            while b": ping" not in data:
                data += client.recv(1024)
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_v4_ajustes(client):
    body = client.get("/api/settings").json()
    assert body["default_mode"] == "audio" and body["target_lufs"] == -14.0
    assert body["true_peak"] == -1.0 and body["data_dir"]
    changed = client.patch("/api/settings", json={"target_lufs": -16, "default_mode": "video"})
    assert changed.json()["target_lufs"] == -16.0 and changed.json()["default_mode"] == "video"
    for bad in ({"data_dir": "/x"}, {"target_lufs": 0}, {"default_quality": "1080"}):
        assert client.patch("/api/settings", json=bad).status_code == 422


@pytest.mark.parametrize("method,path", [("post", "/api/analyze"), ("patch", "/api/settings"),
                                         ("post", "/api/jobs/x/cancel")])
def test_v5_sin_content_type_json_da_415_aunque_no_haya_cuerpo(client, method, path):
    assert getattr(client, method)(path).status_code == 415


def test_v6_ffprobe_no_lee_de_stdin(tmp_path, monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(args, 0, json.dumps({}), "")

    monkeypatch.setattr(safety.shutil, "which", lambda name: name)
    monkeypatch.setattr(safety.subprocess, "run", fake_run)
    safety.ffprobe_json(tmp_path / "x.mp4")
    assert seen["stdin"] is subprocess.DEVNULL

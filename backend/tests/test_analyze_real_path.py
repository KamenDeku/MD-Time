"""La app sin analizador inyectado: el camino real (_analyze_url) por HTTP, con solo YoutubeDL simulado."""

from __future__ import annotations

import inspect
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import api, downloads, flac, identify, locations, recommend
from app.cookies import Cookies
from app.jobs import ItemSpec
from app.main import create_app
from app.safety import ApiError

LIST_URL = "https://www.youtube.com/playlist?list=PLlarga"


class Recorder:
    def __init__(self) -> None:
        self.options: list[dict] = []
        self.fail_first = False
        self.cookiefile_seen: list[bool] = []

    def make(self):
        recorder = self

        class FakeYDL:
            def __init__(self, options):
                recorder.options.append(dict(options))
                recorder.cookiefile_seen.append(bool(options.get("cookiefile")))

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def extract_info(self, url, download=False, **kwargs):
                if recorder.fail_first and len(recorder.options) == 1:
                    raise downloads.DownloadError("Sign in to confirm your age. This video may be inappropriate")
                return {
                    "_type": "playlist", "id": "pl", "title": "Larga", "playlist_count": 1200,
                    "entries": [
                        {"id": f"v{i:09d}"[:11].ljust(11, "x"), "title": f"Canción {i}", "ie_key": "Youtube",
                         "url": f"https://www.youtube.com/watch?v={i:011d}"}
                        for i in range(1, 502)
                    ],
                }

        return FakeYDL


@pytest.fixture
def real(monkeypatch, tmp_path: Path):
    recorder = Recorder()
    ydl = recorder.make()

    @contextmanager
    def fake_youtube_dl(options):
        yield ydl(options).__enter__()

    monkeypatch.setattr(downloads, "_youtube_dl", fake_youtube_dl)
    cookies = Cookies(None)
    app = create_app(data_dir=tmp_path / "datos", cookies=cookies)  # sin analyzer
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        recorder.client = client
        recorder.cookies = cookies
        yield recorder


def post(client, **body):
    return client.post("/api/analyze", json={"url": LIST_URL, "playlist": True, **body},
                       headers={"Origin": "http://127.0.0.1:8765"})


def test_primer_bloque_sin_start_por_el_camino_real(real):
    response = post(real.client)
    assert response.status_code == 200, response.text
    assert real.options[-1]["playlist_items"] == "1:501"
    assert response.json()["start"] == 1


def test_bloque_con_start_llega_a_yt_dlp(real):
    response = post(real.client, start=501)
    assert response.status_code == 200, response.text
    assert real.options[-1]["playlist_items"] == "501:1001"
    assert response.json()["start"] == 501


def test_reintento_con_cookies_conserva_start(real, monkeypatch):
    real.fail_first = True
    monkeypatch.setattr(type(real.cookies), "usable", property(lambda self: True))
    monkeypatch.setattr(downloads, "_with_cookies", _fake_with_cookies)
    response = post(real.client, start=501)
    assert response.status_code == 200, response.text
    assert [o["playlist_items"] for o in real.options] == ["501:1001", "501:1001"]
    assert real.cookiefile_seen == [False, True]


@contextmanager
def _fake_with_cookies(options, cookies, use_cookies):
    options = dict(options)
    if use_cookies:
        options["cookiefile"] = "/dev/null"
    yield options


def _accepts(func, *args, **kwargs):
    inspect.signature(func).bind(*args, **kwargs)


def test_firmas_de_las_funciones_por_defecto_coinciden_con_como_se_llaman(tmp_path):
    ctx = api.AppContext(tmp_path)
    # analizador: lo llama analyze_with_cookies con find_existing y use_cookies/start opcionales
    _accepts(ctx.analyzer, "u", True, lambda *a: None)
    _accepts(ctx.analyzer, "u", True, lambda *a: None, use_cookies=True, start=501)
    # buscador: identify.Identifier llama search(query)
    _accepts(ctx.searcher, "consulta")
    # mezcla: recommend llama reader(video_id)
    _accepts(ctx.mix_reader, "video")
    # miniaturas: flac llama fetch(video_id)
    _accepts(ctx.thumbnail_fetcher, "video")
    # lanzador: ctx.launcher(path)
    _accepts(ctx.launcher, tmp_path)
    # avatares: AvatarCache llama fetch(url)
    _accepts(downloads.fetch_avatar, "https://x")
    # descargador real: jobs llama downloader(spec, report, cancel, find_existing)
    downloader = downloads.make_downloader(tmp_path, ctx.cookies)
    _accepts(downloader, None, lambda **k: None, None, lambda *a: None)

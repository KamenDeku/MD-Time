"""Canal, avatar y miniaturas de /api/analyze (con un yt-dlp falso, sin red)."""

from __future__ import annotations

import pytest

from app import downloads
from app.safety import ApiError

VIDEO = "https://www.youtube.com/watch?v=abc"
CHANNEL = "https://www.youtube.com/channel/UC1"
AVATAR = "https://yt3.googleusercontent.com/foto=s0"


def channel_info() -> dict:
    return {
        "thumbnails": [
            {"id": "banner_uncropped", "url": "https://yt3.googleusercontent.com/banner=s0"},
            {"id": "avatar_uncropped", "url": AVATAR},
        ]
    }


class FakeYDL:
    info: dict = {}
    calls: list = []

    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=False):
        FakeYDL.calls.append((url, self.options))
        return channel_info() if url == CHANNEL else dict(FakeYDL.info)


@pytest.fixture
def ydl(monkeypatch):
    FakeYDL.calls = []
    FakeYDL.info = {
        "id": "abc", "extractor_key": "Youtube", "title": "Canción",
        "channel": "Canal", "uploader": "Otro", "channel_url": CHANNEL,
    }
    monkeypatch.setattr(downloads.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


def test_el_analisis_no_consulta_el_canal(ydl):
    body = downloads.analyze_url(VIDEO, False)
    assert body["uploader"] == "Canal" and body["channel_url"] == CHANNEL
    assert body["channel_avatar"] is None
    assert len(ydl.calls) == 1


def test_avatar_del_canal_pequeno_y_sin_sus_videos(ydl):
    assert downloads.fetch_avatar(CHANNEL) == "https://yt3.googleusercontent.com/foto=s88"
    assert ydl.calls[0][1]["playlist_items"] == "0"


@pytest.mark.parametrize("url", ["http://127.0.0.1/canal", "file:///etc/passwd"])
def test_canal_local_o_no_http_no_se_consulta(ydl, url):
    with pytest.raises(ApiError):
        downloads.fetch_avatar(url)
    assert ydl.calls == []


def test_entradas_con_su_canal_o_el_de_la_lista_si_es_un_canal(ydl):
    ydl.info = {
        "_type": "playlist", "title": "Lista", "channel": "Dueño", "channel_url": CHANNEL,
        "entries": [
            {"id": "a", "url": VIDEO, "title": "Uno", "channel": "Otro canal",
             "channel_url": "https://www.youtube.com/channel/UC2"},
            {"id": "b", "url": VIDEO, "title": "Dos"},
        ],
    }
    first, second = downloads.analyze_url(VIDEO, True)["entries"]
    assert (first["channel"], first["channel_url"][-3:]) == ("Otro canal", "UC2")
    assert second["channel"] is None and second["channel_url"] is None
    ydl.info["thumbnails"] = channel_info()["thumbnails"]
    assert downloads.analyze_url(VIDEO, True)["entries"][1]["channel"] == "Dueño"


def test_miniaturas_de_la_lista(ydl):
    def thumb(width, url=None):
        return {"url": url or f"https://i.ytimg.com/{width}.jpg", "width": width}

    ydl.info = {
        "_type": "playlist", "title": "Lista", "channel": "Canal", "channel_url": CHANNEL,
        "entries": [
            {"id": "a", "url": VIDEO, "title": "Uno",
             "thumbnails": [thumb(336), thumb(168), thumb(60)]},
            {"id": "b", "url": VIDEO, "title": "Dos",
             "thumbnails": [thumb(168, "data:image/png,x")], "thumbnail": "javascript:x"},
        ],
    }
    body = downloads.analyze_url(VIDEO, True)
    assert [entry["thumbnail"] for entry in body["entries"]] == ["https://i.ytimg.com/168.jpg", None]

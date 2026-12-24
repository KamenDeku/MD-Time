"""Link /playlist?list= con playlist=False: YouTube devuelve la lista y se pagina por bloques.

Solo se sustituye YoutubeDL (al nivel más bajo): el recorte lo hace analyze_url con las opciones que
construye, como yt-dlp, que respeta ``playlist_items`` y ``noplaylist``.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from app import downloads

LIST_URL = "https://www.youtube.com/playlist?list=PLlarga"
MIXED_URL = "https://www.youtube.com/watch?v=abcdefghijk&list=PLlarga"
TOTAL = 584


def _entry(i: int) -> dict:
    return {"id": f"{i:011d}", "title": f"Canción {i}", "ie_key": "Youtube",
            "url": f"https://www.youtube.com/watch?v={i:011d}"}


@pytest.fixture
def seen(monkeypatch):
    calls: list[dict] = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options
            calls.append(dict(options))

        def extract_info(self, url, download=False, **kwargs):
            if self.options.get("noplaylist") and "v=" in url:
                return {"id": "abcdefghijk", "title": "Solo", "duration": 100, "webpage_url": url}
            first, last = 1, TOTAL
            if "playlist_items" in self.options:
                a, b = self.options["playlist_items"].split(":")
                first, last = int(a), min(int(b), TOTAL)  # yt-dlp: el final de "1:501" se incluye
            if "playlistend" in self.options:
                last = min(last, self.options["playlistend"])
            return {"_type": "playlist", "id": "pl", "title": "Larga", "playlist_count": TOTAL,
                    "entries": [_entry(i) for i in range(first, last + 1)]}

    @contextmanager
    def fake(options):
        yield FakeYDL(options)

    monkeypatch.setattr(downloads, "_youtube_dl", fake)
    return calls


def test_link_de_lista_sin_playlist_ofrece_cargar_mas(seen):
    data = downloads.analyze_url(LIST_URL, playlist=False)
    assert (data["count"], data["total"], data["has_more"], data["start"]) == (500, TOTAL, True, 1)
    assert seen[-1]["playlist_items"] == "1:501"
    assert seen[-1]["noplaylist"] is True


def test_segundo_bloque_de_84_y_sin_mas(seen):
    data = downloads.analyze_url(LIST_URL, playlist=True, start=501)
    assert (data["count"], data["start"], data["has_more"]) == (84, 501, False)
    assert data["entries"][0]["index"] == 501 and data["entries"][-1]["index"] == TOTAL


def test_watch_con_list_sigue_siendo_un_video(seen):
    data = downloads.analyze_url(MIXED_URL, playlist=False)
    assert data["kind"] == "video"
    assert seen[-1]["noplaylist"] is True


def test_start_sin_playlist_sigue_rechazado(seen):
    with pytest.raises(downloads.ApiError):
        downloads.analyze_url(LIST_URL, playlist=False, start=501)

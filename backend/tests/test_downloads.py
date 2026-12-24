"""§5 y §10: opciones fijas de yt-dlp, y descarga simulada con archivos falsos (§11)."""

from __future__ import annotations

from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from app import downloads
from app.jobs import DownloadResult, ItemSpec
from app.safety import SafetyError

from conftest import make_video, requires_ffmpeg


def test_opciones_de_video_fijan_720p_y_no_recodifican():
    options = downloads.download_options(Path("/tmp"), 7, "video")
    assert options["format"] == downloads.VIDEO_FORMAT
    assert options["format_sort"] == ["res:720", "vcodec:h264", "acodec:aac"]
    assert options["merge_output_format"] == "mp4/mkv"
    assert options["outtmpl"]["default"].endswith("7.%(ext)s")
    assert options["noplaylist"] is True
    assert options["quiet"] is True
    assert options["noprogress"] is True
    assert options["writethumbnail"] is False
    assert options["js_runtimes"] == {"node": {}}
    assert options["retries"] == 3
    assert options["fragment_retries"] == 3
    assert options["max_filesize"] == 8 * 1024**3
    assert options["postprocessors"] == []


def test_opciones_de_audio_no_recodifican():
    options = downloads.download_options(Path("/tmp"), 7, "audio")
    assert options["format"] == downloads.AUDIO_FORMAT
    assert options["format_sort"] == downloads.AUDIO_SORT
    assert options["postprocessors"] == []
    assert "merge_output_format" not in options


def test_opciones_de_analisis_limitan_playlist():
    options = downloads.analyze_options(playlist=True)
    assert options["noplaylist"] is False
    assert options["extract_flat"] == "in_playlist"
    assert options["playlistend"] == 500
    assert options["skip_download"] is True
    assert downloads.analyze_options(playlist=False)["noplaylist"] is True


class FakeYDL:
    """Sustituto de YoutubeDL: escribe un archivo local y no toca la red."""

    info: dict = {}
    media_ext = "mp4"
    write_invalid = False
    audio_codec = None  # "eac3": audio Dolby que no cabe en el .m4a de destino

    def __init__(self, options: dict):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=False):
        return dict(self.info)

    def process_ie_result(self, info, download=True):
        template = self.options["outtmpl"]["default"]
        target = Path(template.replace("%(ext)s", self.media_ext))
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.write_invalid:
            target.write_text("<html>no soy un video</html>", encoding="utf-8")
        elif self.audio_codec == "eac3":
            write_eac3_as(target)
        else:
            make_video(target)
        return info


def write_eac3_as(target: Path) -> None:
    """E-AC3 en MP4 con la extensión pedida: lo que yt-dlp deja con una pista Dolby."""
    from conftest import run_ffmpeg

    mp4 = target.with_suffix(".mp4")
    run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
        "-c:a", "eac3", "-f", "mp4", "-y", str(mp4),
    )
    mp4.replace(target)


@pytest.fixture
def fake_ytdlp(monkeypatch):
    info = {
        "id": "abc123",
        "extractor_key": "Youtube",
        "webpage_url": "https://www.youtube.com/watch?v=abc123",
        "title": "Canción",
        "uploader": "Canal",
        "duration": 1.0,
    }
    FakeYDL.info = info
    FakeYDL.media_ext = "mp4"
    FakeYDL.write_invalid = False
    FakeYDL.audio_codec = None
    monkeypatch.setattr(downloads.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


@requires_ffmpeg
def test_descargador_real_simulado_valida_reempaqueta_y_portada(tmp_path, fake_ytdlp):
    profile: list = []
    cover_source = tmp_path / "miniatura.png"
    from conftest import run_ffmpeg

    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=16x16", "-frames:v", "1", "-y", str(cover_source))

    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job1", item_id=3, url="https://example.com/v", title="X", mode="video")

    original_download = FakeYDL.process_ie_result

    def download_with_cover(self, info, download=True):
        result = original_download(self, info)
        template = self.options["outtmpl"]["default"]
        thumb = Path(template.replace("%(ext)s", "png"))
        thumb.write_bytes(cover_source.read_bytes())
        return result

    FakeYDL.process_ie_result = download_with_cover
    try:
        result = downloader(spec, lambda **kw: profile.append(kw), _NeverCancelled(), lambda *a: None)
    finally:
        FakeYDL.process_ie_result = original_download

    assert isinstance(result, DownloadResult)
    assert result.duplicate is False
    assert result.kind == "video"
    assert result.extractor == "youtube"
    assert result.source_id == "abc123"
    assert result.media is not None and result.media.path.is_file()
    assert result.media.path.suffix == ".mp4"
    assert result.media.acodec and result.media.vcodec
    assert result.media.height == 90
    assert result.cover is not None and result.cover.read_bytes().startswith(b"\xff\xd8")
    assert any(event.get("stage") == "downloading" for event in profile)


@requires_ffmpeg
def test_descargador_descarta_archivo_invalido(tmp_path, fake_ytdlp):
    fake_ytdlp.write_invalid = True
    fake_ytdlp.media_ext = "mp4"
    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job2", item_id=1, url="https://example.com/x", title="X", mode="video")
    with pytest.raises(SafetyError):
        downloader(spec, lambda **kw: None, _NeverCancelled(), lambda *a: None)
    assert not (tmp_path / "datos" / "biblioteca").exists()


def test_descargador_no_baja_duplicados(tmp_path, fake_ytdlp, monkeypatch):
    calls = []

    def download(self, info, download=True):
        calls.append(info)
        return info

    monkeypatch.setattr(fake_ytdlp, "process_ie_result", download)
    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job3", item_id=1, url="https://example.com/x", title="X", mode="audio")
    result = downloader(spec, lambda **kw: None, _NeverCancelled(), lambda *a: "pista-existente")
    assert result.duplicate is True
    assert result.track_id == "pista-existente"
    assert calls == []


def test_error_de_red_se_traduce_en_descarga(tmp_path, monkeypatch):
    class FailingYDL(FakeYDL):
        def extract_info(self, url, download=False):
            raise DownloadError("Unable to download webpage")

    monkeypatch.setattr(downloads.yt_dlp, "YoutubeDL", FailingYDL)
    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job4", item_id=1, url="https://example.com/x", title="X", mode="audio")
    with pytest.raises(Exception) as error:
        downloader(spec, lambda **kw: None, _NeverCancelled(), lambda *a: None)
    assert getattr(error.value, "status_code", None) == 502


def test_audio_prefiere_codecs_que_se_reempaquetan():
    import yt_dlp

    formats = [
        {
            "format_id": "251", "url": "https://x/a", "protocol": "https",
            "ext": "webm", "vcodec": "none", "acodec": "opus",
            "abr": 160, "audio_channels": 2,
        },
        {
            "format_id": "dolby", "url": "https://x/b", "protocol": "https",
            "ext": "m4a", "vcodec": "none", "acodec": "eac3",
            "abr": 384, "audio_channels": 6,
        },
    ]
    info = {"formats": formats, "has_merged_format": False, "incomplete_formats": True}

    def chosen(**params):
        import copy

        data = copy.deepcopy(info)
        with yt_dlp.YoutubeDL({"quiet": True, **params}) as ydl:
            ydl.sort_formats(data)  # igual que antes de elegir el formato
            selector = ydl.build_format_selector(downloads.AUDIO_FORMAT)
            return [f["format_id"] for f in selector(data)]

    # El código de más canales y bitrate ganaba antes: el .m4a con eac3.
    assert chosen() == ["dolby"]
    assert chosen(format_sort=downloads.AUDIO_SORT) == ["251"]


@requires_ffmpeg
def test_audio_eac3_se_reconvierte_y_avisa_en_el_progreso(tmp_path, fake_ytdlp):
    fake_ytdlp.media_ext = "m4a"
    fake_ytdlp.audio_codec = "eac3"
    events: list[dict] = []
    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job5", item_id=1, url="https://example.com/dolby", title="Dolby", mode="audio")

    result = downloader(spec, lambda **kw: events.append(kw), _NeverCancelled(), lambda *a: None)

    assert result.media is not None
    assert result.media.container == "opus"
    assert result.media.acodec == "opus"
    assert any("opus" in str(event.get("message") or "") for event in events)


@requires_ffmpeg
def test_video_reintenta_con_audio_aac_si_el_contenedor_no_lo_admite(
    tmp_path, fake_ytdlp, monkeypatch
):
    calls: list = []
    real_repack = downloads.safety.repack_media

    def repack(source, destination, kind, acodec=None, duration=None):
        calls.append(acodec)
        if acodec is None:
            raise SafetyError("No se pudo reempaquetar el archivo.")
        return real_repack(source, destination, kind, acodec, duration)

    monkeypatch.setattr(downloads.safety, "repack_media", repack)
    events: list[dict] = []
    downloader = downloads.make_downloader(tmp_path / "datos")
    spec = ItemSpec(job_id="job6", item_id=1, url="https://example.com/v", title="X", mode="video")

    result = downloader(spec, lambda **kw: events.append(kw), _NeverCancelled(), lambda *a: None)

    assert calls == [None, "aac"]
    assert result.media is not None and result.media.acodec == "aac"
    assert any("aac" in str(event.get("message") or "") for event in events)


class _NeverCancelled:
    def is_set(self) -> bool:
        return False

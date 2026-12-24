"""Pruebas del motor de medios con material sintético (lavfi). Sin ffmpeg se omiten."""

import re
import shutil
import subprocess
import threading

import pytest

from app import media

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="falta ffmpeg/ffprobe"
)

LOUDNESS = media.Loudness(target_lufs=-14.0, true_peak=-1.0)


def ffmpeg(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-y", *map(str, args)],
        check=True, capture_output=True, encoding="utf-8", errors="replace",
    )


def integrated_lufs(path) -> float:
    """Medición independiente del motor, con el filtro ebur128."""
    stderr = ffmpeg("-i", path, "-map", "0:a:0", "-af", "ebur128", "-f", "null", "-").stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", stderr)[-1])


def stream_md5(path, stream) -> str:
    return ffmpeg("-i", path, "-map", stream, "-c", "copy", "-f", "md5", "-").stdout


def tags(path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags",
         "-of", "default=noprint_wrappers=1", str(path)],
        check=True, capture_output=True, encoding="utf-8",
    ).stdout
    pairs = (line.removeprefix("TAG:").split("=", 1) for line in out.splitlines() if "=" in line)
    return {key.lower(): value for key, value in pairs}


def has_cover(path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", str(path)],
        check=True, capture_output=True, encoding="utf-8",
    ).stdout
    return "DISPOSITION:attached_pic=1" in out or "mimetype=image/jpeg" in out


def make_video(path, size, seconds):
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration={seconds}",
           "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.1:sample_rate=44100:duration={seconds}",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ac", "2", path)
    return path


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("src") / "vídeo de prueba.mp4", "320x180", 8)


@pytest.fixture(scope="module")
def opus(tmp_path_factory):
    path = tmp_path_factory.mktemp("src") / "original.webm"
    ffmpeg("-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.05:duration=8",
           "-metadata", "title=Viejo", "-metadata:s:a", "comment=heredado",
           "-c:a", "libopus", path)
    return path


@pytest.fixture(scope="module")
def cover(tmp_path_factory):
    path = tmp_path_factory.mktemp("src") / "cover.jpg"
    ffmpeg("-f", "lavfi", "-i", "color=red:size=200x200", "-frames:v", "1", path)
    return path


@pytest.mark.parametrize("fmt", media.AUDIO_FORMATS + media.VIDEO_FORMATS)
def test_each_format_trim_loudness_and_cover(fmt, video, cover, tmp_path):
    dst = tmp_path / f"salida.{fmt}"
    stages = []
    media.export(video, dst, fmt, trim=(1.5, 6.5), loudness=LOUDNESS, cover=cover,
                 metadata={"title": "Uno = dos", "artist": "Ñandú", "album": None},
                 on_progress=lambda stage, fraction: stages.append((stage, fraction)))

    info = media.probe(dst)
    assert info.duration == pytest.approx(5.0, abs=0.1)
    assert integrated_lufs(dst) == pytest.approx(LOUDNESS.target_lufs, abs=1.0)
    assert (info.vcodec is not None) == (fmt in media.VIDEO_FORMATS)
    assert info.sample_rate == (48000 if fmt in ("opus", "webm") else 44100)
    assert tags(dst)["title"] == "Uno = dos"
    assert has_cover(dst) == (fmt not in ("wav", "webm"))
    assert {stage for stage, _ in stages} == {"measuring", "encoding"}
    assert all(f is None or 0 <= f <= 1 for _, f in stages)


@pytest.mark.parametrize("fmt", media.AUDIO_FORMATS + media.VIDEO_FORMATS)
def test_channel_tags_are_written(fmt, video, tmp_path):
    dst = tmp_path / f"salida.{fmt}"
    media.export(video, dst, fmt, metadata={
        "album_artist": "Canal X",
        "comment": "Canal: Canal X - https://example.com/canal",
    })

    found = tags(dst)
    assert found["comment"] == "Canal: Canal X - https://example.com/canal"
    if fmt == "wav":  # el INFO de wav no tiene album artist
        assert "album_artist" not in found
    else:
        assert found["album_artist"] == "Canal X"


# Objetivos alcanzables: con picos altos, loudnorm no llega a -9 sin pasar el true peak.
@pytest.mark.parametrize("target", [-23.0, -16.0])
def test_other_targets_reusing_measurement(target, opus, tmp_path):
    loudness = media.Loudness(target_lufs=target)
    measured = media.measure_loudness(opus, loudness)
    for fmt in ("mp3", "opus"):
        dst = tmp_path / f"a.{fmt}"
        media.export(opus, dst, fmt, loudness=loudness, measured=measured)
        assert integrated_lufs(dst) == pytest.approx(target, abs=1.0)


@pytest.mark.parametrize("fmt", ["opus", "ogg"])
def test_copy_replaces_tags_and_adds_ogg_cover(fmt, opus, cover, tmp_path):
    dst = tmp_path / f"a.{fmt}"
    media.export(opus, dst, fmt, metadata={"artist": "Nuevo"}, cover=cover)

    assert stream_md5(dst, "0:a:0") == stream_md5(opus, "0:a:0")
    found = tags(dst)
    assert found["artist"] == "Nuevo"
    assert "title" not in found and "heredado" not in found.values()
    assert has_cover(dst)


@pytest.mark.parametrize("fmt", ["mp4", "mkv"])
def test_video_copied_when_only_metadata_or_volume_change(fmt, video, tmp_path):
    plain, loud = tmp_path / f"a.{fmt}", tmp_path / f"b.{fmt}"
    media.export(video, plain, fmt, metadata={"title": "Uno"})
    media.export(video, loud, fmt, loudness=LOUDNESS)

    for stream in ("0:v:0", "0:a:0"):
        assert stream_md5(plain, stream) == stream_md5(video, stream)
    assert stream_md5(loud, "0:v:0") == stream_md5(video, "0:v:0")
    assert stream_md5(loud, "0:a:0") != stream_md5(video, "0:a:0")


@pytest.mark.parametrize("size, expected", [("1920x1080", (1280, 720)),
                                            ("1080x1920", (720, 1280))])
def test_video_is_limited_to_720p(size, expected, tmp_path):
    src = make_video(tmp_path / "grande.mp4", size, 1)
    dst = tmp_path / "a.mp4"
    media.export(src, dst, "mp4")
    info = media.probe(dst)
    assert (info.width, info.height) == expected


def test_silence_is_exported_without_normalizing(tmp_path):
    src, dst = tmp_path / "silencio.wav", tmp_path / "a.mp3"
    ffmpeg("-f", "lavfi", "-i", "anullsrc=duration=2", "-t", "2", src)
    media.export(src, dst, "mp3", loudness=LOUDNESS)
    assert media.probe(dst).duration == pytest.approx(2.0, abs=0.1)


def test_cancel_during_encoding_removes_output(video, tmp_path):
    cancel = threading.Event()
    dst = tmp_path / "a.webm"
    with pytest.raises(media.Cancelled):
        media.export(video, dst, "webm", trim=(0, 8), cancel=cancel,
                     on_progress=lambda *_: cancel.set())
    assert not dst.exists()


@pytest.mark.parametrize("kwargs, fmt", [
    ({"trim": (5.0, 2.0)}, "mp3"),
    ({"trim": (0.0, 20.0)}, "mp3"),
    ({}, "exe"),
    ({}, "mp4"),  # video desde solo audio
])
def test_invalid_requests(kwargs, fmt, opus, tmp_path):
    with pytest.raises(media.MediaError):
        media.export(opus, tmp_path / "a.out", fmt, **kwargs)
    assert not (tmp_path / "a.out").exists()


def test_never_overwrites(opus):
    before = opus.read_bytes()
    with pytest.raises(media.MediaError):
        media.export(opus, opus, "opus")
    assert opus.read_bytes() == before


def test_protocols_other_than_file_are_rejected(tmp_path):
    playlist = tmp_path / "lista.m3u8"
    playlist.write_text("#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n")
    with pytest.raises(media.MediaError):
        media.probe(playlist)

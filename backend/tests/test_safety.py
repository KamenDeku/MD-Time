"""§7: validación de URLs, nombres, metadatos y rutas."""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

import pytest

from app import safety
from app.safety import ApiError, SafetyError

from conftest import make_audio, make_video, requires_ffmpeg, run_ffmpeg


# -- URLs -------------------------------------------------------------------

@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
        "http://soundcloud.com/artist/track",
        "https://example.com:8443/a?b=c",
    ],
)
def test_url_valida(url):
    assert safety.validate_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/a",
        "javascript:alert(1)",
        "//example.com/a",
        "https:///sin-host",
        "https://user:pass@example.com/a",
        "http://localhost/a",
        "http://127.0.0.1/a",
        "http://127.1.2.3/a",
        "http://10.0.0.8/a",
        "http://192.168.1.10/a",
        "http://172.16.0.5/a",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/a",
        "http://[::1]/a",
        "http://[fd00::1]/a",
        "https://" + "a" * 3000,
    ],
)
def test_url_rechazada(url):
    with pytest.raises(ApiError) as error:
        safety.validate_url(url)
    assert error.value.status_code == 422
    assert error.value.code == "invalid_url"


# -- nombres de archivo -----------------------------------------------------

def test_nombre_normaliza_y_quita_prohibidos():
    assert safety.sanitize_file_name("  a/b:c*d?e|f<g>h\\i  ") == "abcdefghi"


def test_nombre_quita_puntos_y_espacios_finales():
    assert safety.sanitize_file_name("Canción...  ") == "Canción"


def test_nombre_vacio_usa_sin_titulo():
    assert safety.sanitize_file_name("   ") == "sin titulo"
    assert safety.sanitize_file_name("???") == "sin titulo"


@pytest.mark.parametrize("name", ["CON", "con", "PRN", "AUX", "NUL", "COM1", "LPT9"])
def test_nombre_reservado_en_windows(name):
    assert safety.sanitize_file_name(name).startswith("_")


def test_nombre_maximo_120():
    assert len(safety.sanitize_file_name("x" * 500)) == 120


def test_nombre_normaliza_nfc():
    descompuesto = "Cafe\u0301"
    assert safety.sanitize_file_name(descompuesto) == "Café"


# -- metadatos --------------------------------------------------------------

def test_metadatos_acepta_texto_normal():
    assert safety.sanitize_metadata("  Artista  ") == "Artista"


def test_metadatos_rechaza_mas_de_300():
    with pytest.raises(ApiError) as error:
        safety.sanitize_metadata("x" * 301)
    assert error.value.code == "invalid_request"


def test_metadatos_rechaza_caracteres_de_control():
    with pytest.raises(ApiError):
        safety.sanitize_metadata("a\x00b")


# -- rutas ------------------------------------------------------------------

def test_track_id_valido():
    assert safety.validate_track_id("0123456789abcdef0123456789abcdef")


@pytest.mark.parametrize("track_id", ["../x", "A" * 32, "0" * 31, "0" * 33, "g" * 32, ""])
def test_track_id_invalido(track_id):
    with pytest.raises(ApiError) as error:
        safety.validate_track_id(track_id)
    assert error.value.status_code == 404


def test_track_file_rechaza_subcarpetas(tmp_path):
    track_id = "0" * 32
    with pytest.raises(ApiError):
        safety.track_file(tmp_path, track_id, "../otra/archivo.mp4")


def test_track_file_rechaza_escape_por_symlink(tmp_path):
    root = tmp_path / "datos"
    (root / "biblioteca" / ("0" * 32)).mkdir(parents=True)
    outside = tmp_path / "fuera.mp4"
    outside.write_bytes(b"x")
    link = root / "biblioteca" / ("0" * 32) / "original.mp4"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("El sistema no permite symlinks sin privilegios")
    with pytest.raises(ApiError):
        safety.track_file(root, "0" * 32, "original.mp4")


# -- §11: validación de archivos --------------------------------------------

def test_extension_no_permitida(tmp_path):
    fake = tmp_path / "malware.exe"
    fake.write_bytes(b"MZ")
    with pytest.raises(SafetyError):
        safety.inspect_media(fake, "audio")


def test_lista_hls_rechazada_por_extension(tmp_path):
    playlist = tmp_path / "video.m3u8"
    playlist.write_text("#EXTM3U\n#EXT-X-VERSION:3\n", encoding="utf-8")
    with pytest.raises(SafetyError):
        safety.inspect_media(playlist, "video")


@requires_ffmpeg
def test_html_renombrado_no_pasa_ffprobe(tmp_path):
    fake = tmp_path / "video.mp4"
    fake.write_text("<html><body>no soy un video</body></html>", encoding="utf-8")
    with pytest.raises(SafetyError):
        safety.inspect_media(fake, "video")


@requires_ffmpeg
def test_video_valido_audio_y_video(tmp_path):
    path = make_video(tmp_path / "video.mp4")
    info = safety.inspect_media(path, "video")
    assert info.container == "mp4"
    assert info.acodec is not None
    assert info.height == 90
    assert info.duration == pytest.approx(1.0, abs=0.3)


@requires_ffmpeg
def test_audio_sin_video_falla_en_modo_video(tmp_path):
    path = make_audio(tmp_path / "audio.mp3")
    with pytest.raises(SafetyError):
        safety.inspect_media(path, "video")
    assert safety.inspect_media(path, "audio").acodec == "mp3"


@requires_ffmpeg
def test_audio_en_contenedor_webm_es_valido(tmp_path):
    path = tmp_path / "audio.webm"
    run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
        "-c:a", "libopus", "-y", str(path),
    )
    info = safety.inspect_media(path, "audio")
    assert info.container == "webm"
    assert info.acodec == "opus"
    assert info.vcodec is None


@requires_ffmpeg
def test_archivo_sin_audio_es_rechazado(tmp_path):
    path = tmp_path / "solo_video.mp4"
    run_ffmpeg(
        "-f", "lavfi", "-i", "testsrc=size=64x64:duration=0.3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", "-y", str(path),
    )
    with pytest.raises(SafetyError):
        safety.inspect_media(path, "audio")


@requires_ffmpeg
def test_tamano_maximo_se_aplica(tmp_path, monkeypatch):
    path = make_audio(tmp_path / "audio.mp3")
    monkeypatch.setattr(safety, "MAX_MEDIA_BYTES", 10)
    with pytest.raises(SafetyError):
        safety.inspect_media(path, "audio")


@requires_ffmpeg
def test_duracion_maxima_se_aplica(tmp_path, monkeypatch):
    path = make_audio(tmp_path / "audio.mp3", seconds=1.0)
    monkeypatch.setattr(safety, "MAX_DURATION", 0.1)
    with pytest.raises(SafetyError):
        safety.inspect_media(path, "audio")


@requires_ffmpeg
def test_reempaquetado_descarta_subtitulos_y_deja_0644(tmp_path):
    subtitles = tmp_path / "subs.srt"
    subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nhola\n", encoding="utf-8")
    source = tmp_path / "con_subs.mkv"
    run_ffmpeg(
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=0.5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
        "-f", "srt", "-i", str(subtitles),
        "-map", "0:v", "-map", "1:a", "-map", "2:s",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-c:s", "srt",
        "-y", str(source),
    )
    before = safety.ffprobe_json(source)
    assert any(stream.get("codec_type") == "subtitle" for stream in before["streams"])

    destination = tmp_path / "limpio.mka"
    with pytest.raises(SafetyError):
        # .mka no está en la lista blanca, aunque ffmpeg sepa escribirlo.
        safety.repack_media(source, destination, "video")

    destination = tmp_path / "limpio.mkv"
    info = safety.repack_media(source, destination, "video")
    assert info.acodec is not None and info.vcodec == "h264"
    after = safety.ffprobe_json(destination)
    assert not any(stream.get("codec_type") == "subtitle" for stream in after["streams"])
    if os.name != "nt":
        assert destination.stat().st_mode & 0o777 == 0o644


@requires_ffmpeg
def test_eac3_no_cabe_en_m4a_y_se_explica_en_el_detalle(tmp_path):
    """eac3 en .m4a: el muxer ipod no lo admite; el stderr de ffmpeg queda como detalle."""
    source = tmp_path / "dolby.m4a"
    run_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
        "-c:a", "eac3", "-f", "mp4", "-y", str(tmp_path / "dolby.mp4"),
    )
    (tmp_path / "dolby.mp4").replace(source)

    with pytest.raises(SafetyError) as error:
        safety.repack_media(source, tmp_path / "igual.m4a", "audio")

    assert "eac3" in (error.value.detail or "")
    assert "0x" not in (error.value.detail or "")


@requires_ffmpeg
def test_repack_recodifica_el_audio_si_se_pide(tmp_path):
    source = tmp_path / "vorbis.mkv"
    run_ffmpeg(
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=0.5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "libvorbis",
        "-y", str(source),
    )

    info = safety.repack_media(source, tmp_path / "aac.mp4", "video", acodec="aac")

    assert info.acodec == "aac" and info.vcodec == "h264"
    assert info.height == 64


@requires_ffmpeg
def test_miniatura_se_convierte_a_jpg(tmp_path):
    png = tmp_path / "miniatura.png"
    run_ffmpeg("-f", "lavfi", "-i", "color=red:size=16x16", "-frames:v", "1", "-y", str(png))
    destination = safety.convert_thumbnail(png, tmp_path / "cover.jpg")
    assert destination.read_bytes().startswith(b"\xff\xd8")


def test_miniatura_con_extension_rara_se_rechaza(tmp_path):
    fake = tmp_path / "cover.gif"
    fake.write_bytes(b"GIF89a")
    with pytest.raises(SafetyError):
        safety.convert_thumbnail(fake, tmp_path / "cover.jpg")


# -- Detalle de ffmpeg y tiempo límite ---------------------------------------

def test_ffmpeg_detail_oculta_rutas_de_linux():
    detail = safety.ffmpeg_detail("/tmp/md-time/tmp/job/audio.m4a: Permission denied")
    assert detail == "audio.m4a: Permission denied"


def test_ffmpeg_detail_oculta_rutas_de_windows():
    detail = safety.ffmpeg_detail(r"C:\Users\usuario\Music\audio.m4a: Permission denied")
    assert detail == "audio.m4a: Permission denied"


def test_ffmpeg_detail_cambia_los_archivos_por_su_nombre(tmp_path):
    source = tmp_path / "job con espacio" / "entrada.m4a"
    destination = tmp_path / "salida.m4a"
    detail = safety.ffmpeg_detail(
        f"Error opening {source}: Permission denied", paths=(source, destination)
    )
    assert detail == "Error opening entrada.m4a: Permission denied"


def test_ffmpeg_detail_no_rompe_texto_con_barra():
    assert safety.ffmpeg_detail("Codec audio/video no válido") == "Codec audio/video no válido"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/audio/video.m4a",
        "http://example.com/audio/video.m4a",
        "file:///tmp/audio/video.m4a",
    ],
)
def test_ffmpeg_detail_conserva_urls(url):
    assert safety.ffmpeg_detail(url) == url


def test_ffmpeg_detail_conserva_una_url_dentro_de_una_frase():
    text = "Error al abrir https://example.com/audio/video.m4a: Permission denied"
    assert safety.ffmpeg_detail(text) == text


def test_ffmpeg_detail_oculta_ruta_unc_de_windows():
    detail = safety.ffmpeg_detail(r"\\servidor\recurso\audio.m4a: Permission denied")
    assert detail == "audio.m4a: Permission denied"


def test_recode_timeout_crece_con_la_duracion():
    assert safety.recode_timeout(None) == 120
    assert safety.recode_timeout(120) == 300
    assert safety.recode_timeout(12 * 60 * 60) == safety.RECODE_MAX_TIMEOUT


def test_repack_usa_el_tiempo_limite_de_la_duracion(tmp_path, monkeypatch):
    seen = {}

    def fake_run(args, timeout=120):
        seen["timeout"] = timeout
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(safety.shutil, "which", lambda name: name)
    monkeypatch.setattr(safety, "_run", fake_run)
    destination = tmp_path / "media.m4a"
    destination.write_bytes(b"a medias")
    with pytest.raises(SafetyError) as error:
        safety.repack_media(tmp_path / "audio.m4a", destination, "audio", duration=1200.0)
    assert seen["timeout"] == 120 + 1.5 * 1200
    assert not destination.exists()
    assert "tiempo límite" in str(error.value)


@pytest.mark.skipif(os.name == "nt", reason="script sh")
def test_timeout_real_borra_la_salida_a_medias(tmp_path, monkeypatch):
    destination = tmp_path / "media.m4a"
    script = tmp_path / "ffmpeg_falso.sh"
    script.write_text(
        f"#!/bin/sh\nprintf parcial > '{destination}'\nexec sleep 5\n", encoding="utf-8"
    )
    script.chmod(0o755)
    monkeypatch.setattr(safety.shutil, "which", lambda name: str(script))
    monkeypatch.setattr(safety, "recode_timeout", lambda duration: 0.2)
    with pytest.raises(SafetyError) as error:
        safety.repack_media(tmp_path / "audio.m4a", destination, "audio", duration=600.0)
    assert not destination.exists()
    assert "No terminó" in (error.value.detail or "")


# -- red bloqueada en las pruebas (NF7) ---------------------------------------

def test_el_fixture_bloquea_sockets_externos():
    with pytest.raises(AssertionError, match="host externo"):
        socket.create_connection(("example.com", 80), timeout=0.1)
    with pytest.raises(AssertionError, match="host externo"):
        socket.socket().connect(("93.184.216.34", 80))
    with pytest.raises(AssertionError, match="host externo"):
        socket.getaddrinfo("example.com", 80)

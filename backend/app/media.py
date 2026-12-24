"""Motor de medios: exporta un original con ffmpeg (contrato §6, §10 y §11.4).

Funciones puras sobre rutas: sin API ni base de datos. Uso desde el hilo de trabajos::

    from app import media

    loudness = media.Loudness(target_lufs=-14.0, true_peak=-1.0)   # None = no tocar el volumen
    cancel = threading.Event()                                     # .set() cancela
    trim = (12.5, 190.0)                                           # segundos; None = completo

    def on_progress(stage, fraction):   # stage: "measuring" | "encoding"
        ...                             # fraction: 0..1, o None si se desconoce

    # Se mide una vez por pista y recorte, y se reutiliza en todos los formatos.
    measured = media.measure_loudness(src, loudness, trim=trim,
                                      on_progress=on_progress, cancel=cancel)
    media.export(src, tmp_dir / "salida.mp3", "mp3",
                 trim=trim, metadata={"title": "Uno", "artist": "X", "album": "Y"},
                 cover=cover_jpg, loudness=loudness, measured=measured,
                 on_progress=on_progress, cancel=cancel)

- `fmt`: una clave de `AUDIO_FORMATS` o `VIDEO_FORMATS`.
- `dst` no debe existir (así nunca se pisa un original). El llamador lo crea en `tmp/`
  y después lo mueve a `exportados/`. Si algo falla o se cancela, se borra.
- `cover` es un JPG; wav y webm salen sin portada.
- Errores: `MediaError` (mensaje mostrable) y `Cancelled`.
- Se copia sin recodificar siempre que la tabla de §6 lo permite. El video no supera
  720p (lado corto).
"""

from __future__ import annotations

import array
import base64
import json
import math
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .safety import IMAGE_DEMUXERS, MEDIA_DEMUXERS

MAX_SHORT_SIDE = 720

AUDIO_FORMATS = ("mp3", "m4a", "opus", "ogg", "flac", "wav")
VIDEO_FORMATS = ("mp4", "mkv", "webm")

_MUXERS = {"m4a": "ipod", "mkv": "matroska"}  # el resto se llama igual que el formato

# Códecs que cada contenedor admite copiar. None = cualquiera.
_COPY_AUDIO: dict[str, set[str] | None] = {
    "mp3": {"mp3"},
    "m4a": {"aac"},
    "opus": {"opus"},
    "ogg": {"vorbis", "opus"},
    "flac": {"flac"},
    "wav": {"pcm_u8", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"},
    "mp4": {"aac", "mp3", "opus"},
    "mkv": None,
    "webm": {"opus", "vorbis"},
}
_COPY_VIDEO: dict[str, set[str] | None] = {
    "mp4": {"h264", "hevc", "av1", "vp9"},
    "mkv": None,
    "webm": {"vp8", "vp9", "av1"},
}

_OPUS = ["libopus", "-b:a", "160k", "-ar", "48000"]
_AAC_VIDEO = ["aac", "-b:a", "192k"]
_ENCODE_AUDIO = {
    "mp3": ["libmp3lame", "-q:a", "0"],
    "m4a": ["aac", "-b:a", "256k"],
    "opus": _OPUS,
    "ogg": ["libvorbis", "-q:a", "6"],
    "flac": ["flac", "-compression_level", "5"],
    "wav": ["pcm_s16le"],
    "mp4": _AAC_VIDEO,
    "mkv": _AAC_VIDEO,
    "webm": _OPUS,
}
_ENCODE_VIDEO = {
    "mp4": ["-c:v:0", "libx264", "-crf:v:0", "20", "-preset:v:0", "medium",
            "-pix_fmt:v:0", "yuv420p"],
    "mkv": ["-c:v:0", "libx264", "-crf:v:0", "20", "-preset:v:0", "medium"],
    "webm": ["-c:v:0", "libvpx-vp9", "-crf:v:0", "32", "-b:v:0", "0", "-row-mt", "1"],
}

Trim = tuple[float, float]
Progress = Callable[[str, "float | None"], None]


class MediaError(Exception):
    """ffmpeg/ffprobe fallaron o la petición no se puede cumplir."""


class Cancelled(Exception):
    """Se activó la bandera de cancelación."""


@dataclass(frozen=True)
class Loudness:
    target_lufs: float = -14.0
    true_peak: float = -1.0


@dataclass(frozen=True)
class Gain:
    gain_db: float = 0.0


@dataclass(frozen=True)
class Measurement:
    """Resultado de la primera pasada. En silencio total los valores son infinitos."""

    input_i: float
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float


@dataclass(frozen=True)
class Info:
    duration: float
    acodec: str | None
    sample_rate: int | None
    vcodec: str | None  # las portadas incrustadas no cuentan como video
    width: int | None
    height: int | None


def _file(path: Path) -> str:
    # El prefijo evita que ffmpeg lea un nombre como si fuera otro protocolo.
    return f"file:{Path(path).resolve()}"


def _input(path: Path, demuxers: str = MEDIA_DEMUXERS) -> list[str]:
    return ["-protocol_whitelist", "file,pipe", "-format_whitelist", demuxers, "-i", _file(path)]


def probe(src: Path) -> Info:
    """Lee con ffprobe la duración y los primeros streams de audio y video."""
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
           "-format_whitelist", MEDIA_DEMUXERS, "-of", "json", "-show_format", "-show_streams", _file(src)]
    try:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=60)
    except FileNotFoundError as error:
        raise MediaError("ffprobe no está instalado") from error
    except subprocess.TimeoutExpired as error:
        raise MediaError("ffprobe tardó demasiado") from error
    if result.returncode != 0:
        raise MediaError(f"ffprobe no pudo leer el archivo: {result.stderr.strip()[-500:]}")
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    try:
        duration = float(data["format"]["duration"])
    except (KeyError, ValueError) as error:
        raise MediaError("no se conoce la duración del archivo") from error
    rate = audio.get("sample_rate")
    return Info(
        duration=duration,
        acodec=audio.get("codec_name"),
        sample_rate=int(rate) if rate else None,
        vcodec=video.get("codec_name"),
        width=video.get("width"),
        height=video.get("height"),
    )


def _check_trim(trim: Trim | None, duration: float) -> float:
    """Valida el recorte y devuelve la duración de la salida."""
    if trim is None:
        return duration
    start, end = trim
    if not 0 <= start < end <= duration + 0.05:
        raise MediaError(f"recorte fuera de rango: {start}-{end} de {duration:.3f} s")
    return min(end, duration) - start


def _trim_args(trim: Trim | None) -> list[str]:
    # Como opciones de entrada: el corte es exacto porque siempre se recodifica.
    return [] if trim is None else ["-ss", f"{trim[0]:.3f}", "-to", f"{trim[1]:.3f}"]


def _run(args: list[str], stage: str, duration: float,
         on_progress: Progress | None, cancel: threading.Event | None) -> str:
    """Ejecuta ffmpeg informando el progreso y devuelve su stderr."""
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-progress", "pipe:1", *args]
    with tempfile.TemporaryFile() as errors:  # a disco: un pipe lleno bloquearía ffmpeg
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=errors, encoding="utf-8", errors="replace")
        except FileNotFoundError as error:
            raise MediaError("ffmpeg no está instalado") from error

        def watch() -> None:
            while proc.poll() is None:
                if cancel.wait(0.1):
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    return

        watcher = None
        if cancel is not None:
            watcher = threading.Thread(target=watch, daemon=True)
            watcher.start()
        try:
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and on_progress is not None:
                    fraction = None
                    if value.isdigit() and duration > 0:
                        fraction = min(int(value) / 1e6 / duration, 1.0)
                    on_progress(stage, fraction)
            proc.wait()
        finally:
            if proc.poll() is None:  # p. ej. on_progress lanzó una excepción
                proc.kill()
                proc.wait()
            proc.stdout.close()
            if watcher is not None:
                watcher.join()

        if cancel is not None and cancel.is_set():
            raise Cancelled()
        errors.seek(0)
        stderr = errors.read().decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise MediaError(f"ffmpeg falló: {stderr.strip()[-500:]}")
    return stderr


PEAK_RATE = 8000
PEAK_COUNT = 2000
PEAK_TIMEOUT = 900


def peaks(src: Path, duration: float, count: int = PEAK_COUNT) -> dict:
    """Onda para el editor y pico real, en una sola decodificación.

    ``peaks``: el máximo de cada bloque de PCM mono a 8 kHz, de 0 a 1; solo sirve
    para dibujar, porque la mezcla y el remuestreo recortan picos. ``peak_db``: el
    pico de muestra del audio original en dBFS (``None`` si es silencio).

    Se lee por bloques: un archivo de 12 h no entra en memoria.
    """
    block = max(1, math.ceil(duration * PEAK_RATE / count))
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info", *_input(src),
           "-map", "0:a:0", "-ac", "1", "-ar", str(PEAK_RATE), "-f", "s16le", "pipe:1",
           # En coma flotante: así no se recorta un pico por encima de 0 dBFS.
           "-map", "0:a:0", "-af",
           "aformat=sample_fmts=dblp,astats=measure_perchannel=none:measure_overall=Peak_level",
           "-f", "null", "-"]
    with tempfile.TemporaryFile() as errors:
        values, returncode = _read_peaks(cmd, block, errors)
        errors.seek(0)
        stderr = errors.read().decode("utf-8", errors="replace")
    found = re.findall(r"Peak level dB: (\S+)", stderr)
    if returncode != 0 or not values or not found:
        raise MediaError("no se pudo leer la onda del audio")
    peak_db = float(found[-1])
    return {"peaks": values, "peak_db": round(peak_db, 2) if math.isfinite(peak_db) else None}


def _read_peaks(cmd: list[str], block: int, errors) -> tuple[list[float], int]:
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=errors)
    except FileNotFoundError as error:
        raise MediaError("ffmpeg no está instalado") from error
    timer = threading.Timer(PEAK_TIMEOUT, proc.kill)
    timer.start()
    values: list[float] = []
    try:
        with proc.stdout:
            while chunk := proc.stdout.read(block * 2):
                samples = array.array("h", chunk[: len(chunk) // 2 * 2])
                if sys.byteorder == "big":
                    samples.byteswap()
                if samples:
                    loudest = max(max(samples), -min(samples))
                    values.append(round(min(loudest / 32767, 1.0), 3))
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return values, proc.returncode


def _loudnorm(loudness: Loudness) -> str:
    return f"loudnorm=I={loudness.target_lufs}:TP={loudness.true_peak}:LRA=11"


def _gain_filter(gain: Gain) -> str:
    return f"volume={10 ** (gain.gain_db / 20):.9f}:precision=double"


def measure_loudness(src: Path, loudness: Loudness, *, trim: Trim | None = None,
                     on_progress: Progress | None = None,
                     cancel: threading.Event | None = None) -> Measurement:
    """Primera pasada de loudnorm sobre el tramo recortado."""
    duration = _check_trim(trim, probe(src).duration)
    stderr = _run(
        [*_trim_args(trim), *_input(src), "-map", "0:a:0",
         "-af", _loudnorm(loudness) + ":print_format=json", "-f", "null", "-"],
        "measuring", duration, on_progress, cancel,
    )
    try:
        data = json.loads(stderr[stderr.rindex("{"):stderr.rindex("}") + 1])
        return Measurement(**{name: float(data[name]) for name in Measurement.__annotations__})
    except (ValueError, KeyError) as error:
        raise MediaError("no se pudo medir el volumen") from error


def _second_pass(loudness: Loudness, m: Measurement, sample_rate: int) -> str | None:
    if not math.isfinite(m.input_i):  # silencio: no hay nada que igualar
        return None

    def clamp(value: float, low: float, high: float) -> float:
        return min(max(value, low), high)

    # aresample es obligatorio: loudnorm sube la salida a 192 kHz.
    return (
        f"{_loudnorm(loudness)}"
        f":measured_I={clamp(m.input_i, -99, 0)}:measured_TP={clamp(m.input_tp, -99, 99)}"
        f":measured_LRA={clamp(m.input_lra, 0, 99)}"
        f":measured_thresh={clamp(m.input_thresh, -99, 0)}"
        f":offset={clamp(m.target_offset, -99, 99)}:linear=true,aresample={sample_rate}"
    )


def _video_args(info: Info, fmt: str, trim: Trim | None, preserve: bool, same: bool) -> list[str]:
    allowed = None if same else _COPY_VIDEO[fmt]
    too_big = not preserve and min(info.width or 0, info.height or 0) > MAX_SHORT_SIDE
    if trim is None and not too_big and (allowed is None or info.vcodec in allowed):
        return ["-c:v:0", "copy"]
    if too_big:  # expresiones: valen también si ffmpeg rota el cuadro al decodificar
        side = MAX_SHORT_SIDE
        scale = f"scale=w='if(gt(iw,ih),-2,{side})':h='if(gt(iw,ih),{side},-2)'"
    else:
        scale = "scale=trunc(iw/2)*2:trunc(ih/2)*2"  # yuv420p exige lados pares
    return ["-filter:v:0", scale, *_ENCODE_VIDEO[fmt]]


def _add_ogg_cover(dst: Path, cover: Path) -> None:
    # ffmpeg no escribe portadas en Ogg.
    import mutagen
    from mutagen.flac import Picture

    picture = Picture()
    picture.type = 3  # portada
    picture.mime = "image/jpeg"
    picture.data = Path(cover).read_bytes()
    audio = mutagen.File(dst)
    audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
    audio.save()


def export(src: Path, dst: Path, fmt: str, *, trim: Trim | None = None,
           metadata: Mapping[str, str | None] | None = None, cover: Path | None = None,
           loudness: Loudness | None = None, measured: Measurement | None = None,
           gain: Gain | None = None,
           preserve: bool = False, on_progress: Progress | None = None,
           cancel: threading.Event | None = None) -> None:
    """Genera `dst` en el formato pedido, con una sola codificación desde `src`.

    ``preserve`` (archivos propios): se conservan las etiquetas y capítulos del
    origen, y el video no se reduce ni se recodifica si el formato no cambia.
    """
    if fmt not in AUDIO_FORMATS + VIDEO_FORMATS:
        raise MediaError(f"formato no soportado: {fmt}")
    dst = Path(dst)
    if dst.exists():
        raise MediaError("el destino ya existe")
    info = probe(src)
    if info.acodec is None:
        raise MediaError("el archivo no tiene audio")
    is_video = fmt in VIDEO_FORMATS
    if is_video and info.vcodec is None:
        raise MediaError("no se puede exportar video desde un archivo de solo audio")
    duration = _check_trim(trim, info.duration)

    audio_filter = None
    if loudness is not None and gain is not None:
        raise MediaError("no se pueden combinar volumen manual y automático")
    if gain is not None and not -30 <= gain.gain_db <= 12:
        raise MediaError("la ganancia debe estar entre -30 y +12 dB")
    if loudness is not None:
        if measured is None:
            measured = measure_loudness(src, loudness, trim=trim,
                                        on_progress=on_progress, cancel=cancel)
        rate = 48000 if _ENCODE_AUDIO[fmt] is _OPUS else info.sample_rate or 48000
        audio_filter = _second_pass(loudness, measured, rate)
        if fmt == "flac" and audio_filter:  # loudnorm entrega bloques de 2 s y el FLAC de ffmpeg 9 no los admite
            audio_filter += ",asetnsamples=n=4096:p=0"
    elif gain is not None and gain.gain_db:
        audio_filter = _gain_filter(gain)

    args = [*_trim_args(trim), *_input(src)]
    attach = cover is not None and fmt in ("mp3", "m4a", "mp4", "flac")
    if attach:
        args += _input(cover, IMAGE_DEMUXERS)

    if is_video:
        args += ["-map", "0:V:0"]
    args += ["-map", "0:a:0"]
    if attach:
        args += ["-map", "1:v:0"]

    if is_video:
        same = preserve and Path(src).suffix.lower() == f".{fmt}"
        args += _video_args(info, fmt, trim, preserve, same)

    allowed = _COPY_AUDIO[fmt]
    if trim is None and loudness is None and (gain is None or not gain.gain_db) and (allowed is None or info.acodec in allowed):
        args += ["-c:a", "copy"]
    else:
        if audio_filter:
            args += ["-af", audio_filter]
        # Un M4A sin pérdida sigue sin pérdida.
        lossless = preserve and fmt == "m4a" and info.acodec == "alac"
        args += ["-c:a", *(["alac"] if lossless else _ENCODE_AUDIO[fmt])]

    if attach:
        index = 1 if is_video else 0
        args += [f"-c:v:{index}", "mjpeg", f"-disposition:v:{index}", "attached_pic"]

    if preserve:  # Ogg guarda las etiquetas en la pista de audio, no en el contenedor.
        ogg = Path(src).suffix.lower() in (".ogg", ".opus")
        args += ["-map_metadata", "0:s:a:0" if ogg else "0"]
    else:  # Se quita lo heredado, también las etiquetas por stream (ahí las guarda Ogg).
        args += ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1"]
    for key in ("title", "artist", "album", "album_artist", "comment", "genre"):
        value = (metadata or {}).get(key)
        if value:
            args += ["-metadata", f"{key}={value}"]
    if cover is not None and fmt == "mkv":
        args += ["-attach", _file(cover), "-metadata:s:t", "mimetype=image/jpeg",
                 "-metadata:s:t", "filename=cover.jpg"]
    if fmt == "mp3":
        args += ["-id3v2_version", "3"]
    if fmt == "mp4":
        args += ["-movflags", "+faststart"]
    args += ["-f", _MUXERS.get(fmt, fmt), "-n", _file(dst)]

    try:
        _run(args, "encoding", duration, on_progress, cancel)
        if cover is not None and fmt in ("opus", "ogg"):
            _add_ogg_cover(dst, cover)
    except BaseException:
        dst.unlink(missing_ok=True)
        raise

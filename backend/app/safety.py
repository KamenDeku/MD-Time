"""Validaciones de seguridad: URLs, ids, rutas, nombres, metadatos y medios (§7 y §11).

Ninguna función de este módulo recibe una ruta desde la API: las rutas se arman
con ``root / "biblioteca" / track_id / file_name`` y se comprueba que queden
dentro de la raíz antes de tocar el disco.

Los subprocesos de ffmpeg y ffprobe se ejecutan con una lista de argumentos,
sin shell, con ``-nostdin`` y con ``-protocol_whitelist file,pipe``.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

from . import cookies
from .netguard import is_public_ip

# Extensiones finales permitidas en biblioteca/ (nada ejecutable).
AUDIO_EXTS = frozenset({"m4a", "mp3", "opus", "ogg", "flac", "wav"})
VIDEO_EXTS = frozenset({"mp4", "mkv", "webm"})
MEDIA_EXTS = AUDIO_EXTS | VIDEO_EXTS
IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp"})

MAX_URL_LENGTH = 2048
MAX_FILE_NAME = 120
MAX_FILE_NAME_BYTES = 200  # NAME_MAX son 255 bytes; queda sitio para " (n).ext"
MAX_METADATA = 300
MAX_MEDIA_BYTES = 8 * 1024**3  # 8 GiB
MAX_DURATION = 12 * 60 * 60  # 12 h
MAX_JSON_BYTES = 1024 * 1024
MAX_COVER_BYTES = 5 * 1024 * 1024
MAX_JOB_ITEMS = 500
# Canciones que se leen de una lista (YouTube no pasa de 5000); se piden de 500 en 500.
MAX_PLAYLIST_ITEMS = 5000
MAX_IMAGE_SIDE = 4096
MAX_IMAGE_PIXELS = MAX_IMAGE_SIDE * MAX_IMAGE_SIDE

# H4: solo estos demuxers leen archivos descargados (nada de hls, dash ni concat).
MEDIA_DEMUXERS = "mov,matroska,webm,ogg,mp3,flac,wav,aac"
IMAGE_DEMUXERS = "image2,png_pipe,jpeg_pipe,webp_pipe"
# Contenedor que tiene que detectar ffprobe para cada extensión final.
_FORMAT_FOR_EXT = {
    "mp4": "mov", "m4a": "mov", "mkv": "matroska", "webm": "webm", "opus": "ogg",
    "ogg": "ogg", "mp3": "mp3", "flac": "flac", "wav": "wav",
}

TRACK_ID_RE = re.compile(r"^[0-9a-f]{32}$")

_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{base}{n}" for base in ("COM", "LPT") for n in "123456789¹²³"
}
_FORBIDDEN_NAME_CHARS = set('\x00<>:"/\\|?*') | {
    chr(code) for code in range(32)
}
_CONTROL_CHARS = {chr(code) for code in range(32)} | {"\x7f"}


class SafetyError(Exception):
    """Un archivo o una ruta no pasó las comprobaciones.

    ``detail`` guarda la causa real de ffmpeg (stderr recortado) cuando la hay:
    es lo que la Cola muestra en «Detalles».
    """

    def __init__(self, message: str, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.detail = detail or None


class ApiError(Exception):
    """Error con formato común de la API: ``{"error": {"code", "message"}}``."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def not_found(message: str = "No existe.") -> ApiError:
    return ApiError(404, "not_found", message)


def bad_request(code: str, message: str) -> ApiError:
    return ApiError(422, code, message)


# ---------------------------------------------------------------------------
# URLs (§7)
# ---------------------------------------------------------------------------

# Formas numéricas que getaddrinfo entiende y ipaddress no: 2130706433, 127.1, 0x7f.0.0.1...
_NUMERIC_HOST_RE = re.compile(r"(0x[0-9a-f]*|\d+)(\.(0x[0-9a-f]*|\d+))*")


def _is_local_host(hostname: str) -> bool:
    """Se mira el texto; la IP real se vuelve a comprobar al conectar (netguard)."""
    host = unicodedata.normalize("NFKC", hostname).replace("\u3002", ".").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return bool(_NUMERIC_HOST_RE.fullmatch(host))
    return not is_public_ip(host)


def http_url(value: Any) -> Optional[str]:
    """H12: solo http(s) a hosts públicos llega al frontend; lo demás es ``None``."""
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")):
        try:
            host = urlsplit(value).hostname
        except ValueError:
            return None
        if host and not _is_local_host(host):
            return value
    return None


def validate_url(value: str) -> str:
    """Devuelve la URL normalizada o lanza ApiError ``invalid_url``."""
    if not isinstance(value, str) or not value.strip():
        raise bad_request("invalid_url", "La URL está vacía.")
    url = value.strip()
    if len(url) > MAX_URL_LENGTH:
        raise bad_request("invalid_url", "La URL es demasiado larga.")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise bad_request("invalid_url", "La URL no es válida.") from None
    if parts.scheme not in ("http", "https"):
        raise bad_request("invalid_url", "Solo se aceptan links http o https.")
    if not parts.hostname:
        raise bad_request("invalid_url", "La URL no tiene host.")
    if "%" in parts.netloc.split("[")[0] or "\\" in url:
        raise bad_request("invalid_url", "La URL no es válida.")
    if parts.username is not None or parts.password is not None:
        raise bad_request("invalid_url", "La URL no puede llevar usuario ni contraseña.")
    if _is_local_host(parts.hostname):
        raise bad_request("invalid_url", "No se aceptan direcciones locales o privadas.")
    return url


# ---------------------------------------------------------------------------
# Rutas e ids (§7)
# ---------------------------------------------------------------------------

def validate_track_id(track_id: str) -> str:
    if not isinstance(track_id, str) or not TRACK_ID_RE.match(track_id):
        raise not_found("La pista no existe.")
    return track_id


def resolve_inside(root: Path, *parts: str) -> Path:
    """Arma ``root / parts`` y comprueba que el resultado sigue dentro de root."""
    root = Path(root).resolve()
    candidate = root.joinpath(*parts)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise not_found("La ruta no existe.")
    return resolved


def track_dir(root: Path, track_id: str) -> Path:
    validate_track_id(track_id)
    return resolve_inside(root, "biblioteca", track_id)


def track_file(root: Path, track_id: str, file_name: str) -> Path:
    if not file_name or Path(file_name).name != file_name:
        raise not_found("El archivo no existe.")
    return resolve_inside(root, "biblioteca", track_id, file_name)


# ---------------------------------------------------------------------------
# Nombres y metadatos (§7)
# ---------------------------------------------------------------------------

def clean_name_text(name: str) -> str:
    """Sin caracteres prohibidos ni invisibles, todavía sin límite de longitud; puede quedar vacío."""
    text = unicodedata.normalize("NFC", str(name or ""))
    text = "".join(  # Cf: formato y bidi (U+202E); Cs: sustitutos sueltos
        ch for ch in text
        if ch not in _FORBIDDEN_NAME_CHARS and unicodedata.category(ch) not in ("Cc", "Cf", "Cs")
    )
    return text.strip().rstrip(". ")


def sanitize_file_name(
    name: str, max_chars: int = MAX_FILE_NAME, max_bytes: int = MAX_FILE_NAME_BYTES
) -> str:
    """Nombre seguro para exportados/, igual en Windows y en Linux."""
    text = clean_name_text(name)
    if not text:
        return "sin titulo"
    stem = text.split(".", 1)[0].rstrip().upper()
    if stem in _WINDOWS_RESERVED:
        text = "_" + text
    text = text[:max_chars].encode("utf-8")[:max_bytes].decode("utf-8", "ignore")
    return text.rstrip(". ") or "sin titulo"


def sanitize_metadata(value: str, field: str = "valor") -> str:
    if not isinstance(value, str):
        raise bad_request("invalid_request", f"El campo {field} debe ser texto.")
    if len(value) > MAX_METADATA:
        raise bad_request("invalid_request", f"El campo {field} supera 300 caracteres.")
    if any(ch in _CONTROL_CHARS for ch in value):
        raise bad_request("invalid_request", f"El campo {field} tiene caracteres de control.")
    return value.strip()


def chmod_readonly(path: Path) -> None:
    """0644 en Linux/WSL; en Windows no aplica de la misma forma."""
    try:
        os.chmod(path, 0o644)
    except OSError:
        pass


_ANSI_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)

ERROR_KINDS = ("bot_check", "login_required", "unavailable", "forbidden", "music_folder", "other")
ERROR_MESSAGES = {
    "bot_check": "YouTube pidió verificar que no eres un bot. Espera un rato y reintenta.",
    "login_required": "Este video pide iniciar sesión. Agrega tus cookies en Ajustes.",
    "unavailable": "El video ya no está disponible.",
    "forbidden": "YouTube rechazó la descarga (403). Reintenta más tarde.",
}
_BOT_CHECK_RE = re.compile(r"not a bot|not a robot|anti-?bot|bot check", re.IGNORECASE)
_LOGIN_RE = re.compile(
    r"sign in|log ?in required|confirm your age|age-restricted|members-only|"
    r"join this channel|only available for registered users",
    re.IGNORECASE,
)
_UNAVAILABLE_RE = re.compile(
    r"video unavailable|video (?:is )?(?:not|no longer) available|private video|"
    r"video is private|deleted video|video (?:has been|was) (?:removed|deleted)|"
    r"content (?:isn't|is not) available",
    re.IGNORECASE,
)
_FORBIDDEN_RE = re.compile(r"http error 403|\b403\b|forbidden", re.IGNORECASE)


def strip_ansi(text: Any) -> str:
    """Quita códigos de color/control ANSI de un mensaje."""
    return _ANSI_RE.sub("", str(text or ""))


def clean_error_text(text: Any, limit: int = 300) -> str:
    """Mensaje en una línea, sin ANSI y recortado."""
    return " ".join(cookies.redact(strip_ansi(text)).split())[:limit]


def classify_error(text: Any) -> str:
    """Causa común de un error de descarga; ``other`` si no es ninguna."""
    plain = clean_error_text(text)
    if _BOT_CHECK_RE.search(plain) or ("sign in to confirm" in plain.lower() and "bot" in plain.lower()):
        return "bot_check"
    if _LOGIN_RE.search(plain):
        return "login_required"
    if _UNAVAILABLE_RE.search(plain):
        return "unavailable"
    if _FORBIDDEN_RE.search(plain):
        return "forbidden"
    return "other"


def error_fields(text: Any, limit: int = 300) -> dict[str, str]:
    """Campos de un error guardado: causa, mensaje corto y original limpio."""
    original = clean_error_text(text, limit) or "Error desconocido"
    kind = classify_error(original)
    return {
        "error_kind": kind,
        "error": ERROR_MESSAGES.get(kind, original),
        "error_detail": original,
    }


def shorten_for_error(exc: BaseException, limit: int = 300) -> str:
    """Mensaje corto en una línea para la API o job_items.error."""
    text = getattr(exc, "msg", None) or str(exc) or exc.__class__.__name__
    text = " ".join(cookies.redact(strip_ansi(text)).split())
    text = re.sub(r"[a-z]+://\S+", "<url>", text)  # sin direcciones internas en errores
    return text[:limit] or exc.__class__.__name__


# ---------------------------------------------------------------------------
# ffprobe / ffmpeg sobre archivos (§11)
# ---------------------------------------------------------------------------

@dataclass
class MediaInfo:
    container: str
    vcodec: Optional[str]
    acodec: Optional[str]
    height: Optional[int]
    duration: float
    path: Path


def _run(args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",  # las etiquetas de un archivo pueden no ser UTF-8
        timeout=timeout,
        check=False,
    )


# ffmpeg pone delante del error el demuxer y la dirección del contexto.
_FFMPEG_CONTEXT_RE = re.compile(r"^\[[^\]\n]*@\s*0x[0-9a-f]+\]\s*")
# Rutas absolutas: Windows (C:\... o \\servidor\...) y Linux (/tmp/...).
_WINDOWS_PATH_RE = re.compile(r"(?<!\w)(?:[A-Za-z]:[\\/](?!/)|\\\\)[^\s'\"<>|:]*")
_POSIX_PATH_RE = re.compile(r"(?<![\w:.~/\\-])(?<!://)(?<!//)/[^\s'\"<>|,:;()]+")


def _base_name(path: str) -> str:
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1] or "el archivo"


def hide_paths(text: Any, paths: Iterable[Any] = ()) -> str:
    """Cambia rutas por su nombre base: el detalle no muestra dónde está el archivo."""
    clean = str(text or "")
    for path in sorted({str(p) for p in paths if p}, key=len, reverse=True):
        clean = clean.replace(path, _base_name(path))
    clean = _WINDOWS_PATH_RE.sub(lambda match: _base_name(match.group(0)), clean)
    return _POSIX_PATH_RE.sub(lambda match: _base_name(match.group(0)), clean)


def ffmpeg_detail(
    stderr: Any, limit: int = 300, paths: Iterable[Any] = ()
) -> Optional[str]:
    """Primera línea de error de ffmpeg, sin ANSI, contexto ni rutas internas.

    ``paths`` son los archivos que se pasaron a ffmpeg: se cambian por su nombre
    base aunque tengan espacios.
    """
    for line in strip_ansi(stderr).splitlines():
        text = clean_error_text(
            hide_paths(_FFMPEG_CONTEXT_RE.sub("", line), paths), limit
        )
        if text:
            return text
    return None


def _check_ext(path: Path, allowed: frozenset[str]) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in allowed:
        raise SafetyError(f"Extensión no permitida: .{ext or '(sin extensión)'}")
    return ext


def ffprobe_json(path: Path, demuxers: str = MEDIA_DEMUXERS) -> dict:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise SafetyError("ffprobe no está instalado.")
    result = _run(
        [
            ffprobe,
            "-v", "error",
            "-protocol_whitelist", "file,pipe",
            "-format_whitelist", demuxers,
            "-max_pixels", str(MAX_IMAGE_PIXELS),
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise SafetyError("ffprobe no reconoce el archivo.")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        raise SafetyError("ffprobe devolvió datos inválidos.") from None


def _positive_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0 or number != number or number == float("inf"):
        return None
    return number


def inspect_media(path: Path, kind: str) -> MediaInfo:
    """Valida extensión, tamaño, contenedor y pistas. No modifica el archivo."""
    path = Path(path)
    if not path.is_file():
        raise SafetyError("El archivo no existe.")
    try:
        ext = _check_ext(path, MEDIA_EXTS)
    except SafetyError:
        raise
    size = path.stat().st_size
    if size <= 0:
        raise SafetyError("El archivo está vacío.")
    if size > MAX_MEDIA_BYTES:
        raise SafetyError("El archivo supera 8 GiB.")
    data = ffprobe_json(path)
    format_info = data.get("format") or {}
    streams = data.get("streams") or []
    if _FORMAT_FOR_EXT[ext] not in str(format_info.get("format_name") or "").split(","):
        raise SafetyError(f"El contenido no es un .{ext}.")
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    video = [
        s
        for s in streams
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    if not audio:
        raise SafetyError("El archivo no tiene pista de audio.")
    if kind == "video" and not video:
        raise SafetyError("El archivo no tiene pista de video.")
    duration = _positive_float(format_info.get("duration"))
    if duration is None:
        duration = _positive_float((audio[0] or {}).get("duration"))
    if duration is None:
        raise SafetyError("No se pudo leer la duración.")
    if duration > MAX_DURATION:
        raise SafetyError("La duración supera 12 horas.")
    height = None
    vcodec = None
    if video:
        vcodec = video[0].get("codec_name")
        try:
            height = int(video[0].get("height") or 0) or None
        except (TypeError, ValueError):
            height = None
    return MediaInfo(
        container=ext,
        vcodec=vcodec,
        acodec=audio[0].get("codec_name"),
        height=height,
        duration=duration,
        path=path,
    )


RECODE_BASE_TIMEOUT = 120.0  # margen fijo de ffmpeg
RECODE_TIMEOUT_FACTOR = 1.5  # segundos por segundo de audio
RECODE_MAX_TIMEOUT = 60 * 60.0  # tope: 1 h


def recode_timeout(duration: Optional[float]) -> float:
    """Tiempo límite de ffmpeg: 120 s + 1,5 × duración, con tope de 1 h."""
    try:
        seconds = float(duration) if duration else 0.0
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds != seconds or seconds < 0:  # NaN o negativo
        seconds = 0.0
    return min(RECODE_BASE_TIMEOUT + RECODE_TIMEOUT_FACTOR * seconds, RECODE_MAX_TIMEOUT)


def _discard(path: Path) -> None:
    """Borra una salida a medias (p. ej. tras un timeout de ffmpeg)."""
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def repack_media(
    source: Path,
    destination: Path,
    kind: str,
    acodec: Optional[str] = None,
    duration: Optional[float] = None,
) -> MediaInfo:
    """Reempaqueta y descarta adjuntos, subtítulos y datos.

    Con ``acodec`` (p. ej. ``libopus`` o ``aac``) el audio se recodifica: es la
    salida cuando el códec original no cabe en ningún contenedor permitido.
    ``duration`` (segundos del audio) fija el tiempo límite de ffmpeg.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise SafetyError("ffmpeg no está instalado.")
    _check_ext(source, MEDIA_EXTS)
    _check_ext(destination, MEDIA_EXTS)
    maps = ["-map", "0:a:0"]
    if kind == "video":  # V mayúscula: las portadas incrustadas no son video
        maps = ["-map", "0:V:0", "-map", "0:a:0"]
    if acodec is None:
        codecs = ["-c", "copy"]
    elif kind == "video":
        codecs = ["-c:v", "copy", "-c:a", acodec]
    else:
        codecs = ["-c:a", acodec]
    timeout = recode_timeout(duration)
    try:
        result = _run(
            [
                ffmpeg,
                "-nostdin",
                "-v", "error",
                "-protocol_whitelist", "file,pipe",
                "-format_whitelist", MEDIA_DEMUXERS,
                "-i", str(source),
                *maps,
                "-map_metadata", "-1",
                "-map_chapters", "-1",
                *codecs,
                "-y",
                str(destination),
            ],
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        _discard(destination)  # ffmpeg deja un archivo a medias
        raise SafetyError(
            "ffmpeg superó el tiempo límite y se canceló.",
            f"No terminó en {int(timeout)} s.",
        ) from None
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        raise SafetyError(
            "No se pudo reempaquetar el archivo.",
            ffmpeg_detail(result.stderr, paths=(source, destination)),
        )
    chmod_readonly(destination)
    return inspect_media(destination, kind)


def image_extension(data: bytes) -> Optional[str]:
    """Tipo de una imagen por sus bytes mágicos: jpg, png, webp o ``None``."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


THUMBNAIL_SCALE = "scale=w='min(iw,1280)':h=-2"
# Portada del usuario: cabe en 1000x1000 sin deformarse.
COVER_SCALE = "scale=w='min(iw,1000)':h='min(ih,1000)':force_original_aspect_ratio=decrease"


def convert_thumbnail(source: Path, destination: Path, scale: str = THUMBNAIL_SCALE) -> Path:
    """Vuelve a codificar la miniatura a JPG; si falla, quien llama la descarta."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise SafetyError("ffmpeg no está instalado.")
    _check_ext(source, IMAGE_EXTS)
    if source.stat().st_size > MAX_COVER_BYTES:
        raise SafetyError("La miniatura supera 5 MB.")
    streams = ffprobe_json(source, IMAGE_DEMUXERS).get("streams") or [{}]
    width, height = streams[0].get("width") or 0, streams[0].get("height") or 0
    if not 0 < width <= MAX_IMAGE_SIDE or not 0 < height <= MAX_IMAGE_SIDE:
        raise SafetyError("La miniatura tiene un tamaño no permitido.")
    result = _run(
        [
            ffmpeg,
            "-nostdin",
            "-v", "error",
            "-protocol_whitelist", "file,pipe",
            "-format_whitelist", IMAGE_DEMUXERS,
            "-max_pixels", str(MAX_IMAGE_PIXELS),
            "-i", str(source),
            "-frames:v", "1",
            "-vf", scale,
            "-q:v", "2",
            "-y",
            str(destination),
        ]
    )
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        raise SafetyError("No se pudo convertir la miniatura.")
    chmod_readonly(destination)
    return destination


def extract_cover(source: Path, destination: Path) -> Optional[Path]:
    """Portada incrustada de un archivo propio, recodificada a JPG; si falla, ``None``."""
    try:
        streams = ffprobe_json(source).get("streams") or []
        index = next(
            s["index"] for s in streams if s.get("disposition", {}).get("attached_pic")
        )
        result = _run(
            [
                "ffmpeg", "-nostdin", "-v", "error",
                "-protocol_whitelist", "file,pipe",
                "-format_whitelist", MEDIA_DEMUXERS,
                "-max_pixels", str(MAX_IMAGE_PIXELS),
                "-i", str(source),
                "-map", f"0:{int(index)}", "-frames:v", "1",
                "-vf", COVER_SCALE, "-q:v", "2", "-y", str(destination),
            ]
        )
    except (SafetyError, StopIteration, KeyError, ValueError, OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        return None
    return destination

"""Análisis de links y descarga real con yt-dlp + ffmpeg.

yt-dlp se usa como librería. Las opciones las fija siempre el servidor (§5);
el cliente nunca manda opciones de yt-dlp. Antes de mover nada a
``biblioteca/`` el archivo pasa las comprobaciones de ``safety`` (§11).
"""

from __future__ import annotations

import hashlib
import itertools
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

import yt_dlp
from yt_dlp.utils import (
    DownloadCancelled,
    DownloadError,
    ExtractorError,
    UnsupportedError,
)

from . import identify, netguard, safety
from .cookies import Cookies
from .jobs import DownloadResult, FindExisting, ItemSpec, Report
from .safety import ApiError, MediaInfo, SafetyError

MIN_FREE_BYTES = 2 * 1024**3
# Lo que puede salir de yt-dlp antes de sus postprocesadores; HLS nativo deja MPEG-TS.
RAW_DEMUXERS = safety.MEDIA_DEMUXERS + ",mpegts"
# Extensión de audio según el códec, para extraerlo sin recodificar.
_AUDIO_EXT = {"opus": "opus", "aac": "m4a", "mp3": "mp3", "vorbis": "ogg", "flac": "flac"}
# Códec y contenedor cuando el original no cabe en ninguno de _AUDIO_EXT (eac3, ac3, dts...).
_AUDIO_FALLBACK = ("opus", "libopus")
# Audio de reserva en modo video si el contenedor final no admite el original.
_VIDEO_ACODEC = "aac"

# §11.1: sin plugins externos (se lee al cargar los plugins de yt-dlp).
os.environ["YTDLP_NO_PLUGINS"] = "1"

# Cada análisis devuelve un bloque de hasta PLAYLIST_LIMIT canciones; la lista entera
# se pide por bloques hasta safety.MAX_PLAYLIST_ITEMS (el tope que admite YouTube).
PLAYLIST_LIMIT = 500
# Solo sirven para proponer nombres.
MAX_DESCRIPTION = 5000
MAX_TAGS = 50
# source_meta (G1): campos de yt-dlp capados al guardar.
MAX_SOURCE_ITEMS = 10
# El avatar es un adorno: se pide aparte y con poca paciencia (segundos).
AVATAR_TIMEOUT = 6.0
MIX_LIMIT = 25  # canciones que se leen de un Mix de YouTube
MIX_TIMEOUT = 40.0  # segundos máximos por Mix (la lectura entera, no cada conexión)
MIX_SOCKET_TIMEOUT = 10.0
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
THUMBNAIL_WIDTH = 120  # ancho mínimo de la miniatura de cada fila
THUMBNAIL_TIMEOUT = 10.0
THUMBNAIL_CHUNK = 64 * 1024
MAX_FILESIZE = 8 * 1024**3
EJS_PACKAGE = "yt-dlp-ejs"
NODE_MIN_VERSION = (22, 0, 0)

# Calidad fija (§10): 720p y, si no hay, la inferior más cercana (480p).
# H6: solo HTTP y manifiestos que yt-dlp descarga él mismo (nada de rtmp, rtsp, f4m...).
_PROTOCOLS = r"[protocol~='^(https?|m3u8|m3u8_native|http_dash_segments)(\+|$)']"
VIDEO_FORMAT = f"bv*{_PROTOCOLS}+ba{_PROTOCOLS}/b{_PROTOCOLS}"
AUDIO_FORMAT = f"ba{_PROTOCOLS}/b{_PROTOCOLS}"
VIDEO_SORT = ["res:720", "vcodec:h264", "acodec:aac"]
# Sin esto gana el audio de más canales (eac3 5.1): un .m4a que no se puede reempaquetar.
AUDIO_SORT = ["acodec"]


def _base_options() -> dict[str, Any]:
    return {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "noprogress": True,
        "noplaylist": True,
        "cachedir": False,
        "js_runtimes": {"node": {}},
        "remote_components": [],
        # Con un proxy el filtro de netguard vería la IP del proxy y no la de destino.
        "proxy": "",
    }


def analyze_options(playlist: bool = False) -> dict[str, Any]:
    options = _base_options()
    options.update(
        {
            "skip_download": True,
            "noplaylist": not playlist,
            "extract_flat": "in_playlist",
            "playlistend": PLAYLIST_LIMIT,
        }
    )
    return options


def download_options(
    tmp_dir: Path,
    item_id: int,
    mode: str,
    progress_hooks: Optional[list] = None,
    postprocessor_hooks: Optional[list] = None,
) -> dict[str, Any]:
    options = _base_options()
    options.update(
        {
            "outtmpl": {"default": str(Path(tmp_dir) / f"{item_id}.%(ext)s")},
            "writethumbnail": False,
            # H5: la miniatura y el audio se procesan después de validar (safety).
            "postprocessors": [],
            "postprocessor_args": {
                "ffmpeg_i": ["-protocol_whitelist", "file,pipe", "-format_whitelist", RAW_DEMUXERS],
            },
            "extract_flat": "in_playlist",  # H7: no recorrer una playlist entera
            "playlist_items": "1",
            "hls_prefer_native": True,
            "skip_unavailable_fragments": False,
            "concurrent_fragment_downloads": 1,  # el filtro de red es por hilo
            "retries": 3,
            "fragment_retries": 3,
            "max_filesize": MAX_FILESIZE,
            "progress_hooks": list(progress_hooks or []),
            "postprocessor_hooks": list(postprocessor_hooks or []),
        }
    )
    if mode == "video":
        options.update(
            {
                "format": VIDEO_FORMAT,
                "format_sort": list(VIDEO_SORT),
                "merge_output_format": "mp4/mkv",
            }
        )
    else:
        options["format"] = AUDIO_FORMAT
        options["format_sort"] = list(AUDIO_SORT)
    return options


@contextmanager
def _youtube_dl(options: dict[str, Any]) -> Iterator[Any]:
    """YoutubeDL con el filtro de red puesto (H2)."""
    with netguard.guard(), yt_dlp.YoutubeDL(options) as ydl:
        director = getattr(ydl, "_request_director", None)
        if director is not None:
            # curl_cffi y otros conectan desde C, sin pasar por el filtro.
            for name in set(director.handlers) - {"Urllib", "Requests", "Websockets"}:
                director.handlers.pop(name)
        yield ydl


@contextmanager
def _with_cookies(options: dict[str, Any], cookies: Optional[Cookies], use: bool) -> Iterator[dict]:
    """Opciones con una copia temporal de las cookies (nunca la ruta del usuario)."""
    if not use or cookies is None or not cookies.usable:
        yield options
        return
    with cookies.temp_copy() as copy:
        yield {**options, "cookiefile": str(copy), "logger": cookies.logger()}


_LIMITED = ("429", "too many requests", "rate-limit", "rate limit", "not a bot", "captcha")


def search_youtube(query: str) -> list[dict]:
    """Título, canal y enlace de los primeros resultados; no descarga nada (netguard)."""
    options = analyze_options(playlist=True)
    options.update({"socket_timeout": AVATAR_TIMEOUT, "retries": 0, "extractor_retries": 0})
    try:
        with _youtube_dl(options) as ydl:
            info = ydl.extract_info(f"ytsearch{identify.RESULTS}:{query}", download=False)
    except (DownloadError, ExtractorError) as exc:
        if any(mark in str(exc).lower() for mark in _LIMITED):
            raise identify.RateLimited() from None
        raise
    return [
        {
            "title": str(entry.get("title") or "")[:300],
            "channel": str(entry.get("channel") or entry.get("uploader") or "")[:300],
            "url": entry.get("url") or entry.get("webpage_url"),
        }
        for entry in list((info or {}).get("entries") or [])[: identify.RESULTS]
        if entry and entry.get("title")
    ]


def _mix_text(value: Any, limit: int = 300) -> Optional[str]:
    return value[:limit] if isinstance(value, str) else None


def _mix_entry(entry: Any) -> Optional[dict]:
    """Lo mínimo de una entrada del Mix; el id se valida y el resto se recorta."""
    if not isinstance(entry, dict):
        return None
    video_id = entry.get("id")
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        return None
    if str(entry.get("ie_key") or "youtube").lower() != "youtube":
        return None
    duration = entry.get("duration")
    return {
        "id": video_id,
        "title": _mix_text(entry.get("title")),
        "channel": _mix_text(entry.get("channel") or entry.get("uploader")),
        "duration": float(duration) if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None,
        "live_status": _mix_text(entry.get("live_status"), 40),
        "availability": _mix_text(entry.get("availability"), 40),
    }


def read_mix(video_id: str, timeout: float = MIX_TIMEOUT) -> list[dict]:
    """Las primeras canciones del Mix de YouTube de un video (``list=RD<id>``).

    Solo lee la lista (``extract_flat``): no baja medios. Va sin cookies a propósito:
    no hace falta la cuenta del usuario y las recomendaciones no deben influirla.
    La URL se arma aquí con un id validado. ``identify.RateLimited`` avisa de que
    YouTube limita o pide sesión; cualquier otro fallo se propaga.
    """
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        raise SafetyError("El video no es válido.")
    url = f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}"
    options = analyze_options(playlist=True)
    options.update({
        "socket_timeout": MIX_SOCKET_TIMEOUT, "retries": 0, "extractor_retries": 0,
        "playlistend": MIX_LIMIT, "playlist_items": f"1-{MIX_LIMIT}",
    })
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            with _youtube_dl(options) as ydl:
                info = ydl.extract_info(url, download=False)
                entries = (info or {}).get("entries") if isinstance(info, dict) else None
                # La lista puede ser perezosa: se recorre dentro del filtro de red.
                box["entries"] = [
                    found for found in map(_mix_entry, itertools.islice(entries or (), MIX_LIMIT)) if found
                ]
        except BaseException as exc:  # se reenvía al hilo que llama
            box["error"] = exc

    thread = threading.Thread(target=work, name="musica-mix", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError("YouTube tardó demasiado en responder.")
    error = box.get("error")
    if error is not None:
        if isinstance(error, (DownloadError, ExtractorError)):
            message = safety.shorten_for_error(error)
            kind = safety.classify_error(message)
            if kind == "bot_check" or any(mark in message.lower() for mark in _LIMITED):
                raise identify.RateLimited(
                    "YouTube está limitando las lecturas. Lo ya leído se conserva; vuelve a intentarlo más tarde."
                ) from None
            if kind == "login_required":
                raise identify.RateLimited(
                    "YouTube pide iniciar sesión para este Mix. Lo ya leído se conserva."
                ) from None
        raise error
    return box["entries"]


class _NoRedirect(HTTPRedirectHandler):
    """La miniatura solo sale de i.ytimg.com: una redirección no se sigue."""

    def redirect_request(self, *args):
        return None


class _ThumbnailRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if safety.http_url(newurl) is None:
            raise SafetyError("La redirección de la miniatura no es válida.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# De mayor a menor; hqdefault no se usa porque trae franjas negras.
_THUMBNAILS = ("maxresdefault", "hq720", "mqdefault")


def fetch_thumbnail(video_id: str) -> bytes:
    """Miniatura de un video (netguard, host fijo, sin proxy y con límite de tamaño)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise SafetyError("El video no es válido.")
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with netguard.guard():
        for name in _THUMBNAILS:
            url = f"https://i.ytimg.com/vi/{video_id}/{name}.jpg"
            try:
                with opener.open(url, timeout=AVATAR_TIMEOUT) as response:
                    data = response.read(safety.MAX_COVER_BYTES + 1)
            except HTTPError:  # no todos los videos tienen la grande
                continue
            if len(data) > safety.MAX_COVER_BYTES:
                raise SafetyError("La miniatura supera 5 MB.")
            return data
    raise SafetyError("El video no tiene miniatura.")


def _download_thumbnail(url: str, destination: Path, cancel) -> Path:
    """Descarga una portada con límites antes de dejarla en el directorio de trabajo."""
    if cancel.is_set():
        raise DownloadCancelled()
    if safety.http_url(url) is None:
        raise SafetyError("La URL de la miniatura no es válida.")
    opener = build_opener(ProxyHandler({}), _ThumbnailRedirect())
    deadline = time.monotonic() + THUMBNAIL_TIMEOUT
    partial = destination.with_suffix(destination.suffix + ".part")
    partial.unlink(missing_ok=True)
    total = 0
    prefix = bytearray()
    try:
        with netguard.guard():
            remaining = max(0.1, deadline - time.monotonic())
            with opener.open(url, timeout=remaining) as response, open(partial, "wb") as target:
                length = response.headers.get("Content-Length")
                if length and int(length) > safety.MAX_COVER_BYTES:
                    raise SafetyError("La miniatura supera 5 MB.")
                while True:
                    if cancel.is_set():
                        raise DownloadCancelled()
                    if time.monotonic() >= deadline:
                        raise SafetyError("La descarga de la miniatura tardó demasiado.")
                    raw = getattr(getattr(response, "fp", None), "raw", None)
                    sock = getattr(raw, "_sock", None)
                    if sock is not None:
                        sock.settimeout(max(0.1, deadline - time.monotonic()))
                    chunk = response.read(min(THUMBNAIL_CHUNK, safety.MAX_COVER_BYTES + 1 - total))
                    if not chunk:
                        break
                    total += len(chunk)
                    if len(prefix) < 16:
                        prefix.extend(chunk[: 16 - len(prefix)])
                    if total > safety.MAX_COVER_BYTES:
                        raise SafetyError("La miniatura supera 5 MB.")
                    target.write(chunk)
        extension = safety.image_extension(bytes(prefix))
        if extension is None:
            raise SafetyError("La miniatura no es una imagen válida.")
        result = destination.with_suffix(f".{extension}")
        os.replace(partial, result)
        return result
    finally:
        partial.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Errores
# ---------------------------------------------------------------------------

def map_ytdlp_error(exc: BaseException) -> ApiError:
    """Traduce una excepción de yt-dlp al error común de la API."""
    message = safety.shorten_for_error(exc)  # ya sin rutas de cookies
    if safety.classify_error(message) == "login_required":
        return ApiError(403, "login_required", message)
    if netguard.BLOCKED_MARK in message:
        return ApiError(422, "invalid_url", "La URL apunta a una dirección local o privada.")
    if isinstance(exc, UnsupportedError):
        return ApiError(422, "unsupported_url", message)
    if isinstance(exc, DownloadError):
        inner = getattr(exc, "exc_info", None)
        inner_type = inner[0] if inner else None
        if isinstance(inner_type, type) and issubclass(inner_type, UnsupportedError):
            return ApiError(422, "unsupported_url", message)
        text = safety.shorten_for_error(exc).lower()
        if "unsupported url" in text or "drm" in text:
            return ApiError(422, "unsupported_url", message)
        return ApiError(502, "extractor_error", message)
    if isinstance(exc, ExtractorError):
        if exc.__class__.__name__ == "UnsupportedError" or "drm" in message.lower():
            return ApiError(422, "unsupported_url", message)
        return ApiError(502, "extractor_error", message)
    return ApiError(502, "extractor_error", message)


# ---------------------------------------------------------------------------
# Analizar
# ---------------------------------------------------------------------------

def _extractor_of(info: dict, fallback: str = "desconocido") -> str:
    value = (
        info.get("extractor_key")
        or info.get("extractor")
        or info.get("ie_key")
        or fallback
    )
    return str(value).lower()


def _source_id(info: dict, url: str) -> str:
    value = info.get("id") or info.get("display_id")
    if value:
        return str(value)
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def _existing(find_existing: Any, extractor: str, source_id: str, kind: str) -> Optional[str]:
    if find_existing is None:
        return None
    return find_existing(extractor, source_id, kind)


def _thumbnails(info: dict) -> list[dict]:
    """Miniaturas de yt-dlp con URL http(s); lo demás no sale del servidor."""
    return [
        item for item in info.get("thumbnails") or []
        if isinstance(item, dict) and safety.http_url(item.get("url"))
    ]


def _small_thumbnail(info: dict) -> Optional[str]:
    """La más pequeña que aún se ve bien en una fila de la lista."""
    items = _thumbnails(info)
    wide = [item for item in items if (item.get("width") or 0) >= THUMBNAIL_WIDTH]
    if wide:
        return min(wide, key=lambda item: item["width"])["url"]
    return safety.http_url(info.get("thumbnail")) or (items[-1]["url"] if items else None)


def _avatar_in(info: dict) -> Optional[str]:
    for item in _thumbnails(info):
        if "avatar" in str(item.get("id") or ""):
            # YouTube da el original (=s0); basta una copia de 88 px.
            return re.sub(r"=s0$", "=s88", item["url"])
    return None


def fetch_avatar(channel_url: str) -> Optional[str]:
    """Avatar de un canal: solo sus datos, sin sus videos, con netguard."""
    options = analyze_options(playlist=True)
    options.update(
        {
            "playlist_items": "0",
            "socket_timeout": AVATAR_TIMEOUT,
            "retries": 0,
            "extractor_retries": 0,
        }
    )
    with _youtube_dl(options) as ydl:
        info = ydl.extract_info(safety.validate_url(channel_url), download=False)
    return _avatar_in(info or {})


def _channel_of(info: dict) -> tuple[Optional[str], Optional[str]]:
    """Nombre y URL http(s) del canal de origen, si el sitio los da."""
    name = info.get("channel") or info.get("uploader")
    url = safety.http_url(info.get("channel_url")) or safety.http_url(info.get("uploader_url"))
    if url and len(url) > safety.MAX_URL_LENGTH:
        url = None
    return (str(name)[:safety.MAX_METADATA] if name else None), url


def _video_payload(info: dict, url: str, find_existing: Any) -> dict:
    extractor = _extractor_of(info)
    source_id = _source_id(info, url)
    thumbnail = safety.http_url(info.get("thumbnail"))
    duration = info.get("duration")
    channel, channel_url = _channel_of(info)
    return {
        "kind": "video",
        "url": safety.http_url(info.get("webpage_url")) or url,
        "title": info.get("title") or "sin titulo",
        "uploader": channel,
        "channel_url": channel_url,
        "channel_avatar": _avatar_in(info),
        "duration": float(duration) if isinstance(duration, (int, float)) else None,
        "thumbnail": thumbnail,
        "existing": {
            "video": _existing(find_existing, extractor, source_id, "video"),
            "audio": _existing(find_existing, extractor, source_id, "audio"),
        },
    }


def _entry_payload(
    entry: dict,
    index: int,
    parent_extractor: str,
    find_existing: Any,
    parent_channel: tuple[Optional[str], Optional[str]] = (None, None),
) -> dict:
    url = safety.http_url(entry.get("url")) or safety.http_url(entry.get("webpage_url"))
    title = entry.get("title")
    duration = entry.get("duration")
    available = bool(url) and bool(title) and title not in (
        "[Private video]", "[Deleted video]", "[Video unavailable]",
    ) and not entry.get("is_unavailable")
    existing = {"video": None, "audio": None}
    if available:
        extractor = _extractor_of(entry, parent_extractor)
        source_id = entry.get("id") or _source_id(entry, url)
        existing = {
            "video": _existing(find_existing, extractor, source_id, "video"),
            "audio": _existing(find_existing, extractor, source_id, "audio"),
        }
    channel, channel_url = _channel_of(entry)
    if not channel and not channel_url:
        channel, channel_url = parent_channel
    return {
        "index": index,
        "url": url,
        "title": title or "[No disponible]",
        "thumbnail": _small_thumbnail(entry) if available else None,
        "duration": float(duration) if isinstance(duration, (int, float)) else None,
        "available": available,
        "channel": channel,
        "channel_url": channel_url,
        "existing": existing,
    }


def playlist_block(start: Optional[int]) -> tuple[int, int]:
    """Primer y último índice (1-based, incluidos) del bloque que se pide.

    ``start`` ausente es el comienzo de la lista. Más allá del tope no hay bloque.
    """
    first = 1 if start is None else start
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise ApiError(422, "invalid_range", "El comienzo de la lista debe ser un número desde 1.")
    if first > safety.MAX_PLAYLIST_ITEMS:
        raise ApiError(
            422,
            "playlist_limit",
            f"Se alcanzó el máximo de {safety.MAX_PLAYLIST_ITEMS} canciones por lista.",
        )
    return first, min(first + PLAYLIST_LIMIT - 1, safety.MAX_PLAYLIST_ITEMS)


def analyze_url(
    url: str,
    playlist: bool,
    find_existing: Any = None,
    use_cookies: bool = False,
    cookies: Optional[Cookies] = None,
    start: Optional[int] = None,
) -> dict:
    """Devuelve el JSON de un video o de una playlist (sin descargar).

    Con ``start`` devuelve el bloque que empieza en ese índice real de la lista.
    yt-dlp no salta: para llegar al elemento N recorre los N-1 anteriores (en
    YouTube, sus páginas), pero sin extraerlos. Se pide un elemento más que el bloque
    para saber, aunque la lista no diga su total, si quedan más.
    """
    if start is not None and not playlist:
        raise ApiError(422, "invalid_range", "El comienzo solo vale al analizar una lista.")
    # Siempre por bloques: un link /playlist?list= llega con playlist=False y YouTube devuelve
    # igual la lista; sin pedir un elemento de más no sabríamos si quedan canciones.
    # noplaylist sigue según `playlist`: watch?v=..&list=.. da un solo video.
    first, last = playlist_block(start)
    options = analyze_options(playlist)
    options.pop("playlistend", None)
    options["playlist_items"] = f"{first}:{last + 1}"
    try:
        with _with_cookies(options, cookies, use_cookies) as options:
            with _youtube_dl(options) as ydl:
                info = ydl.extract_info(url, download=False)
    except DownloadCancelled:
        raise
    except (DownloadError, ExtractorError) as exc:
        raise map_ytdlp_error(exc) from None
    except Exception as exc:  # red, Geo, etc.
        raise map_ytdlp_error(exc) from None
    if not info:
        raise ApiError(422, "unsupported_url", "yt-dlp no reconoce la URL.")
    if info.get("_type") in ("playlist", "multi_video") and info.get("entries") is not None:
        entries = list(info.get("entries") or [])
        more = len(entries) > last - first + 1
        entries = entries[: last - first + 1]
        parent_extractor = _extractor_of(info)
        total = info.get("playlist_count")
        if isinstance(total, bool) or not isinstance(total, int) or total < 0:
            total = None
        if total is None and not more:
            total = first - 1 + len(entries)  # la lista se acabó: ese es su total
        limit_reached = more and last >= safety.MAX_PLAYLIST_ITEMS
        channel, channel_url = _channel_of(info)
        avatar = _avatar_in(info)
        # Si el link es un canal, sus videos no repiten de quién son.
        own = (channel, channel_url) if avatar else (None, None)
        return {
            "kind": "playlist",
            "title": info.get("title") or "sin titulo",
            "uploader": channel,
            "channel_url": channel_url,
            "channel_avatar": avatar,
            "count": len(entries),
            "start": first,
            "total": total,
            "has_more": more and not limit_reached,
            "limit_reached": limit_reached,
            "max_items": safety.MAX_PLAYLIST_ITEMS,
            "truncated": more,
            "entries": [
                _entry_payload(entry or {}, index, parent_extractor, find_existing, own)
                for index, entry in enumerate(entries, start=first)
            ],
        }
    return _video_payload(info, url, find_existing)


# ---------------------------------------------------------------------------
# Descargar
# ---------------------------------------------------------------------------

def _check_info(info: Optional[dict]) -> dict:
    """Rechaza antes de bajar lo que no es un solo video terminado (H3, H7)."""
    if not info:
        raise ApiError(422, "unsupported_url", "yt-dlp no reconoce la URL.")
    if info.get("_type") in ("playlist", "multi_video"):
        raise SafetyError("Es una lista: analízala y elige sus elementos.")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise SafetyError("No se descargan transmisiones en vivo.")
    duration = info.get("duration")
    if isinstance(duration, (int, float)) and duration > safety.MAX_DURATION:
        raise SafetyError("La duración supera 12 horas.")
    return info


def _check_free_space(root: Path, info: dict) -> None:
    formats = info.get("requested_formats") or [info]
    expected = sum(f.get("filesize") or f.get("filesize_approx") or 0 for f in formats)
    if shutil.disk_usage(root).free < MIN_FREE_BYTES + expected:
        raise SafetyError("No hay espacio libre suficiente en el disco.")


def _item_bytes(tmp_dir: Path, item_id: int) -> int:
    total = 0
    for path in tmp_dir.glob(f"{item_id}.*"):
        try:
            total += path.stat().st_size
        except OSError:  # yt-dlp acaba de renombrarlo o borrarlo
            pass
    return total


def _check_raw_file(path: Path) -> None:
    """H5: antes de que un ffmpeg de yt-dlp abra el archivo (merge o fixup)."""
    if path.is_file():
        safety.ffprobe_json(path, RAW_DEMUXERS)


def _media_candidates(tmp_dir: Path, item_id: int) -> list[Path]:
    prefix = f"{item_id}."
    found = []
    for path in tmp_dir.iterdir():
        if not path.is_file() or not path.name.startswith(prefix):
            continue
        ext = path.suffix.lower().lstrip(".")
        if ext in safety.MEDIA_EXTS:
            found.append(path)
    return sorted(found, key=lambda path: path.stat().st_size, reverse=True)


def _source_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:safety.MAX_METADATA] or None


def _source_list(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    found: list[str] = []
    for item in items:
        text = _source_text(item)
        if text and text not in found:
            found.append(text)
        if len(found) >= MAX_SOURCE_ITEMS:
            break
    return found


def _source_year(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value == int(value):
        year = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        year = int(value.strip())
    else:
        return None
    return year if 1800 <= year <= 2200 else None


def source_meta_of(info: dict) -> dict:
    """Metadatos de la fuente que YouTube (o SoundCloud) da en ``info`` (G1)."""
    meta = {
        "track": _source_text(info.get("track")),
        "artist": _source_text(info.get("artist") or info.get("creator")),
        "album": _source_text(info.get("album")),
        "release_year": _source_year(info.get("release_year")),
        "genres": _source_list(info.get("genre") or info.get("genres")),
        "categories": _source_list(info.get("categories")),
    }
    return {key: value for key, value in meta.items() if value not in (None, [], "")}


def _cover_candidate(tmp_dir: Path, item_id: int) -> Optional[Path]:
    prefix = f"{item_id}."
    for path in tmp_dir.iterdir():
        if path.is_file() and path.name.startswith(prefix):
            ext = path.suffix.lower().lstrip(".")
            if ext in safety.IMAGE_EXTS:
                return path
    return None


def make_downloader(data_dir: Path, cookies: Optional[Cookies] = None):
    """Fábrica del descargador real (inyectable en pruebas con uno falso)."""
    root = Path(data_dir)

    def download_item(
        spec: ItemSpec,
        report: Report,
        cancel,
        find_existing: FindExisting,
    ) -> DownloadResult:
        tmp_dir = root / "tmp" / spec.job_id
        tmp_dir.mkdir(parents=True, exist_ok=True)

        def progress_hook(data: dict) -> None:
            if cancel.is_set():
                raise DownloadCancelled()
            status = data.get("status")
            downloaded = data.get("downloaded_bytes")
            # H3: max_filesize no cubre fragmentos ni respuestas sin Content-Length.
            if max(downloaded or 0, _item_bytes(tmp_dir, spec.item_id)) > MAX_FILESIZE:
                raise SafetyError("La descarga supera 8 GiB.")
            if status == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                ratio = None
                if total and downloaded is not None:
                    ratio = min(max(downloaded / total, 0.0), 1.0)
                report(
                    stage="downloading",
                    progress=ratio,
                    downloaded_bytes=downloaded,
                    total_bytes=int(total) if total else None,
                    speed=data.get("speed"),
                    eta=data.get("eta"),
                )
            elif status == "finished":
                _check_raw_file(Path(data.get("filename") or ""))
                report(stage="processing", progress=1.0, force=True)

        def postprocessor_hook(data: dict) -> None:
            if cancel.is_set():
                raise DownloadCancelled()
            if data.get("status") == "started":
                report(stage="processing", progress=None, force=True)

        options = download_options(
            tmp_dir, spec.item_id, spec.mode, [progress_hook], [postprocessor_hook]
        )
        try:
            with _with_cookies(options, cookies, spec.use_cookies) as options, \
                    _youtube_dl(options) as ydl:
                info = _check_info(ydl.extract_info(spec.url, download=False))
                extractor = _extractor_of(info)
                source_id = _source_id(info, spec.url)
                existing = find_existing(extractor, source_id, spec.mode)
                if existing:
                    return DownloadResult(duplicate=True, track_id=existing)
                _check_free_space(tmp_dir, info)
                report(stage="downloading", progress=0.0, force=True)
                thumbnail_url = _small_thumbnail(info)
                if thumbnail_url:
                    try:
                        _download_thumbnail(
                            thumbnail_url,
                            tmp_dir / f"{spec.item_id}-thumbnail.bin",
                            cancel,
                        )
                    except DownloadCancelled:
                        raise
                    except (OSError, SafetyError, ValueError):
                        pass
                # El mismo info que se validó: no se extrae la URL dos veces.
                ydl.process_ie_result(info, download=True)
        except (DownloadCancelled, SafetyError, ApiError):
            raise
        except Exception as exc:  # DownloadError, ExtractorError, red...
            raise map_ytdlp_error(exc) from None

        report(stage="processing", progress=None, force=True)
        candidates = _media_candidates(tmp_dir, spec.item_id)
        if not candidates:
            raise SafetyError("La descarga no produjo un archivo de audio o video.")
        media: Optional[MediaInfo] = None
        source_file: Optional[Path] = None
        last_error = "Archivo no válido."
        for candidate in candidates:
            try:
                media = safety.inspect_media(candidate, spec.mode)
                source_file = candidate
                break
            except SafetyError as exc:
                last_error = str(exc)
        if media is None or source_file is None:
            raise SafetyError(last_error)

        ext = media.container
        acodec: Optional[str] = None
        original = media.acodec or ""
        if spec.mode == "audio":  # solo el audio; si el códec no cabe, se recodifica
            if original in _AUDIO_EXT:
                ext = _AUDIO_EXT[original]
            else:
                ext, acodec = _AUDIO_FALLBACK
                report(
                    stage="processing", progress=None, force=True,
                    message=(
                        f"El audio venía en {original or 'un códec desconocido'} "
                        f"y se convierte a {ext}."
                    ),
                )
        safe_name = f"{spec.item_id}-seguro.{ext}"
        safe_path = tmp_dir / safe_name
        try:
            safe_media = safety.repack_media(
                source_file, safe_path, spec.mode, acodec, media.duration
            )
        except SafetyError as exc:
            # Mismo criterio en modo video: antes que fallar, se reencode el audio.
            if spec.mode != "video" or ext == "webm":
                raise SafetyError(f"Reempaquetado rechazado: {exc}", exc.detail) from None
            report(
                stage="processing", progress=None, force=True,
                message=(
                    f"El audio no cabía en el contenedor {ext} "
                    f"y se convierte a {_VIDEO_ACODEC}."
                ),
            )
            try:
                safe_media = safety.repack_media(
                    source_file, safe_path, spec.mode, _VIDEO_ACODEC, media.duration
                )
            except SafetyError as retry:
                raise SafetyError(f"Reempaquetado rechazado: {retry}", retry.detail) from None

        cover: Optional[Path] = None
        thumbnail = _cover_candidate(tmp_dir, spec.item_id)
        if thumbnail is not None:
            try:
                cover = safety.convert_thumbnail(thumbnail, tmp_dir / f"{spec.item_id}-cover.jpg")
            except SafetyError:
                cover = None

        artist = (
            info.get("artist")
            or info.get("creator")
            or info.get("uploader")
            or info.get("channel")
        )
        channel, channel_url = _channel_of(info)
        return DownloadResult(
            channel=channel,
            channel_url=channel_url,
            description=str(info.get("description") or "")[:MAX_DESCRIPTION] or None,
            tags=tuple(str(tag)[:100] for tag in (info.get("tags") or [])[:MAX_TAGS]),
            kind=spec.mode,
            extractor=extractor,
            source_id=source_id,
            source_url=safety.http_url(info.get("webpage_url")) or spec.url,
            title=info.get("title") or spec.title,
            artist=artist,
            album=info.get("album"),
            source_meta=source_meta_of(info),
            media=safe_media,
            cover=cover,
        )

    return download_item

"""Endpoints de la API, validación de entrada y errores comunes (§4, §7 y §8).

La API nunca recibe rutas: solo ids y URLs. Las rutas del disco se arman con
``safety`` y se comprueba que queden dentro de la raíz de datos.
"""

from __future__ import annotations

import asyncio
import hashlib
import _thread
import json
import logging
import mimetypes
import os
import shutil
import signal
import threading
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Optional

from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (
    ai_names, archivos, catalog, desktop, downloads, enuso, exports, favoritos, flac, folders, genres, identify, local, locations, media,
    musicout, naming, recommend, safety, suggestions,
)
from .channels import AvatarCache
from .cookies import MAX_BYTES as COOKIES_MAX_BYTES
from .cookies import Cookies, CookieError, NotSaved
from . import config as config_module
from .config import PORT, PUBLIC_PORT, allowed_origins, check_data_dir
from .db import Database, utc_now
from .jobs import EventBus, JobManager
from .renamer import Renamer
from .safety import ApiError, not_found, validate_url

ALLOWED_ORIGINS = allowed_origins(PORT, PUBLIC_PORT)
CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
BODY_METHODS = {"POST", "PUT", "PATCH"}
MAX_JSON_BYTES = safety.MAX_JSON_BYTES
COVER_TYPES = ("image/jpeg", "image/png", "image/webp")
COOKIES_TYPE = ("application/octet-stream",)
AI_ORIGIN_PATHS = {"/api/ai", "/api/ai/check", "/api/names/ai", "/api/names/ai/cancel"}
AI_MAX_BYTES = 64 * 1024
NO_STORE_PATHS = {"/api/ai", "/api/ai/check", "/api/cookies", "/api/integrations", "/api/folders/check"}

# H12: el HTML servido no ejecuta nada ajeno; solo las miniaturas vienen de fuera.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' https:; style-src 'self' 'unsafe-inline';"
    " object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)

MIME_TYPES = {
    ".opus": "audio/ogg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}


def _mime_for(name: str) -> str:
    ext = Path(name).suffix.lower()
    return MIME_TYPES.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"


class AppContext:
    """Estado del proceso: raíz de datos, base de datos, bus y trabajos."""

    def __init__(
        self,
        data_dir: Path,
        analyzer=None,
        downloader=None,
        cookies: Optional[Cookies] = None,
        avatar_fetcher=None,
        local_dir: Optional[Path] = None,
        launcher=None,
        searcher=None,
        thumbnail_fetcher=None,
        mix_reader=None,
        ai_provider_factory=None,
    ) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.bus = EventBus()
        self.cookies = cookies or Cookies.from_env()
        self.analyzer = analyzer or self._analyze_url
        self._downloader = downloader
        self.local = local.LocalLibrary(local_dir or local.default_local_dir())
        self.avatars = AvatarCache(
            avatar_fetcher or downloads.fetch_avatar,
            lambda url, avatar: self.db.set_channel_avatar(url, avatar),
        )
        self.peaks_lock = threading.Lock()  # una onda a la vez
        self._db: Optional[Database] = None
        self._jobs: Optional[JobManager] = None
        self._renamer: Optional[Renamer] = None
        self.rules_lock = threading.Lock()
        # request_id → (job_id, huella del contenido) de las descargas ya creadas (solo en memoria y acotado).
        self.download_requests: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self.download_lock = threading.Lock()
        self.favoritos_lock = threading.Lock()
        self.launcher = launcher or locations.open_in_folder
        self.searcher = searcher or downloads.search_youtube
        self._identifier: Optional[identify.Identifier] = None
        self.mix_reader = mix_reader or downloads.read_mix
        self._ai_factory = ai_provider_factory or self._default_ai_provider
        self._ai_runner: Optional[ai_names.AiRunner] = None
        self._ai_status: dict[str, tuple[tuple, ai_names.Availability]] = {}
        self.ai_lock = threading.Lock()
        self._recommender: Optional[recommend.Recommender] = None
        self.thumbnail_fetcher = thumbnail_fetcher or downloads.fetch_thumbnail
        self._flac: Optional[flac.FlacService] = None
        self.latido: Optional[enuso.Latido] = None  # __main__ la toma antes de escuchar
        self.desktop = desktop.Desktop.from_env()
        self.restart_lock = threading.Lock()
        self.restarting = False
        # __main__ lo sustituye por el cierre ordenado con código de salida.
        self.request_exit = lambda code: _thread.interrupt_main(signal.SIGINT)

    def _analyze_url(self, url, playlist, find_existing, use_cookies=False, start=None):
        return downloads.analyze_url(
            url, playlist, find_existing, use_cookies=use_cookies, cookies=self.cookies, start=start
        )

    def analyze_with_cookies(self, url: str, playlist: bool, start: Optional[int] = None) -> dict:
        """Analiza; pide sesión → un reintento con cookies si hay activas (o siempre, en modo always)."""
        cookies = self.cookies
        if cookies.mode == "always" and cookies.usable:
            attempts = [True]
        else:
            attempts = [False, True] if cookies.usable else [False]
        for index, use in enumerate(attempts):
            kwargs: dict = {"use_cookies": True} if use else {}
            if start is not None:
                kwargs["start"] = start  # sin él, el analizador recibe lo mismo que siempre
            try:
                return self.analyzer(url, playlist, self.db.find_track, **kwargs)
            except ApiError as exc:
                last = index == len(attempts) - 1
                kind = safety.classify_error(exc.message)
                if exc.code == "login_required" or kind == "login_required":
                    if not last:
                        continue
                    raise ApiError(exc.status_code, "login_required", cookies.login_message()) from None
                if kind == "bot_check" and not last:
                    continue
                raise
        raise AssertionError("sin intentos")  # pragma: no cover

    @property
    def renamer(self) -> Renamer:
        if self._renamer is None:
            self._renamer = Renamer(self.db, self.local, self.data_dir)
        return self._renamer

    @property
    def identifier(self) -> identify.Identifier:
        if self._identifier is None:
            self._identifier = identify.Identifier(self.db, self.bus, self.searcher, self._engine)
        return self._identifier

    # -- sugerencias con IA -----------------------------------------------------------------
    @staticmethod
    def _default_ai_provider(cfg: dict):
        return ai_names.make_provider(cfg["provider"], cfg["model"], cfg["runner"], cfg["wsl_distro"])

    @property
    def ai_runner(self) -> ai_names.AiRunner:
        if self._ai_runner is None:
            self._ai_runner = ai_names.AiRunner(self.db, self.bus, self._engine)
        return self._ai_runner

    def ai_config(self) -> tuple[dict, Optional[str]]:
        return config_module.load_ai_config(ai_names.PROVIDERS)

    def ai_provider(self, cfg: dict, provider_id: Optional[str] = None):
        return self._ai_factory({**cfg, "provider": provider_id or cfg["provider"]})

    def ai_availability(self, cfg: dict, provider_id: str, force: bool = False) -> Optional[ai_names.Availability]:
        """Estado guardado en memoria; solo se vuelve a comprobar (subprocesos) con ``force`` o si no hay."""
        key = (cfg["model"], cfg["runner"], cfg["wsl_distro"])
        with self.ai_lock:
            cached = self._ai_status.get(provider_id)
        if cached and cached[0] == key and not force:
            return cached[1]
        if not force:
            return None
        found = self.ai_provider(cfg, provider_id).available()
        with self.ai_lock:
            self._ai_status[provider_id] = (key, found)
        return found

    @property
    def recommender(self) -> recommend.Recommender:
        if self._recommender is None:
            self._recommender = recommend.Recommender(self.db, self.bus, self.local, self.mix_reader)
        return self._recommender

    @property
    def flac(self) -> flac.FlacService:
        if self._flac is None:
            self._flac = flac.FlacService(self.db, self.local, self.data_dir, self.thumbnail_fetcher)
        return self._flac

    def _engine(self) -> naming.Engine:
        return naming.Engine(naming.load_rules(self.data_dir)[0])

    @property
    def db(self) -> Database:
        if self._db is None:
            self._db = Database(self.data_dir / "musica.db")
        return self._db

    @property
    def jobs(self) -> JobManager:
        if self._jobs is None:
            downloader = self._downloader or downloads.make_downloader(self.data_dir, self.cookies)
            self._jobs = JobManager(
                self.db, self.bus, self.data_dir, downloader, avatar_of=self.avatar_of,
                library=self.local, converter=self.flac, cookies=self.cookies,
            )
        return self._jobs

    def avatar_of(self, channel_url: str) -> Optional[str]:
        """Avatar ya conocido, sin salir a la red."""
        return self.avatars.peek(channel_url) or self.db.channel_avatar(channel_url)

    def startup(self) -> None:
        check_data_dir(self.data_dir)
        if self.latido is None:  # arrancado sin __main__: antes de tocar la biblioteca
            latido = enuso.Latido(self.data_dir, on_lost=self.library_lost)
            latido.acquire()
            self.latido = latido
        self.db.vigilar = self.latido.perdida
        for name in ("biblioteca", "exportados", "tmp"):
            folder = self.data_dir / name
            folder.mkdir(parents=True, exist_ok=True)
            # Un enlace (o junction) haría borrar y escribir fuera de MUSICA_DIR.
            if folder.resolve() != self.data_dir.resolve() / name:
                raise RuntimeError(f"{folder} no puede ser un enlace a otra carpeta.")
        self.db.recover_interrupted()
        self._clean_tmp()
        musicout.clean_stale(self.local.root)  # solo temporales propios de una caída
        self.cookies.cleanup_orphans()

    def _clean_tmp(self) -> None:
        """H3: restos de una caída (ningún trabajo sigue vivo al arrancar)."""
        for child in (self.data_dir / "tmp").iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)

    def library_lost(self) -> None:
        """Otro MD-Time tomó la biblioteca: no se escribe más, los trabajos paran y se sale con 4."""
        if self._db is not None:
            self._db.bloquear()
        if self._jobs is not None:
            self._jobs.stop()
        self.request_exit(enuso.EXIT_EN_USO)

    def close(self) -> None:
        # Puede cerrarse recién despertado, antes del siguiente latido.
        if self.latido is not None and self.latido.perdida() and self._db is not None:
            self._db.bloquear()
        if self._identifier is not None:
            self._identifier.close()
        if self._ai_runner is not None:
            self._ai_runner.close()
        if self._recommender is not None:
            self._recommender.close()
        if self._jobs is not None:
            self._jobs.close()
        if self._db is not None:
            self._db.close()
        self.release_library()  # lo último: ya no se escribe nada más

    def release_library(self) -> None:
        if self.latido is not None:
            self.latido.release()
            self.latido = None


# ---------------------------------------------------------------------------
# Cuerpos de las peticiones
# ---------------------------------------------------------------------------

MAX_DOWNLOAD_REQUESTS = 256


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    playlist: bool = False
    # Índice (desde 1) del primer elemento del bloque; el tope se valida con mensaje propio.
    start: Optional[int] = Field(None, ge=1)


class FavoritoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str
    url: str


class AvatarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


class DownloadItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    title: Optional[str] = None
    name: Optional[str] = Field(None, max_length=300)


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["audio", "video"]
    items: list[DownloadItem] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)
    # Clave de la petición: repetirla (doble clic, reintento tras un corte) devuelve el
    # mismo trabajo en lugar de crear otro.
    request_id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{8,64}$")


class TrackPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    # None explícito vuelve a genre_source = 'auto'; una lista pasa a 'user'.
    genres: Optional[list[str]] = Field(None, max_length=genres.MAX_USER_GENRES)


class GenresFillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_ids: Optional[list[str]] = Field(None, max_length=safety.MAX_JOB_ITEMS)
    force: bool = False


class TrimRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)


class ExportMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    genre: Optional[str] = None


class ExportTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: str
    trim: Optional[TrimRange] = None
    metadata: Optional[ExportMetadata] = None
    file_name: Optional[str] = Field(None, max_length=safety.MAX_METADATA)


class LoudnessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    mode: Literal["auto", "manual"] = "auto"
    target_lufs: Optional[float] = Field(None, ge=-30, le=-5)
    gain_db: Optional[float] = Field(None, ge=-30, le=12)
    true_peak: Optional[float] = Field(None, ge=-9, le=0)


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracks: list[ExportTrack] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)
    formats: list[Literal[media.AUDIO_FORMATS + media.VIDEO_FORMATS]] = Field(min_length=1)
    loudness: Optional[LoudnessRequest] = None
    cover: bool = True


class LocalExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[str] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)
    format: Literal[("keep",) + media.AUDIO_FORMATS + media.VIDEO_FORMATS] = "keep"
    mode: Literal["auto", "manual"] = "auto"
    target_lufs: Optional[float] = Field(None, ge=-30, le=-5)
    gain_db: Optional[float] = Field(None, ge=-30, le=12)


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobItemsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_ids: Optional[list[int]] = Field(None, min_length=1, max_length=safety.MAX_JOB_ITEMS)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_mode: Optional[Literal["audio", "video"]] = None
    target_lufs: Optional[float] = Field(None, ge=-30, le=-5)
    true_peak: Optional[float] = Field(None, ge=-9, le=0)


class ChannelRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: str = Field(min_length=1, max_length=80)
    channel: Optional[str] = Field(None, max_length=safety.MAX_METADATA)
    channel_url: Optional[str] = Field(None, max_length=safety.MAX_URL_LENGTH)


class ProposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracks: list[str] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)
    playlist: Optional[str] = Field(None, max_length=safety.MAX_METADATA)


class PreviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=safety.MAX_METADATA)
    channel: Optional[str] = Field(None, max_length=safety.MAX_METADATA)
    channel_url: Optional[str] = Field(None, max_length=safety.MAX_URL_LENGTH)
    artist: Optional[str] = Field(None, max_length=safety.MAX_METADATA)
    playlist: Optional[str] = Field(None, max_length=safety.MAX_METADATA)
    n: Optional[int] = Field(None, ge=1, le=100000)


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PreviewItem] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)


class RenameChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=64)
    name: str = Field(min_length=1, max_length=300)


class RenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[RenameChoice] = Field(min_length=1, max_length=local.MAX_FILES)


class RecommendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["track", "job", "library"]
    id: Optional[str] = Field(None, max_length=64)
    refresh: bool = False


class IdentifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)


class AiSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = None
    provider: Optional[str] = Field(None, max_length=32)
    model: Optional[str] = Field(None, max_length=64)
    style_examples: Optional[bool] = None
    runner: Optional[str] = Field(None, max_length=8)
    wsl_distro: Optional[str] = Field(None, max_length=64)


class AiNamesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracks: Optional[list[str]] = Field(None, min_length=1, max_length=ai_names.MAX_OPERATION_ITEMS)
    files: Optional[list[str]] = Field(None, min_length=1, max_length=ai_names.MAX_OPERATION_ITEMS)

    @model_validator(mode="after")
    def _one(self) -> "AiNamesRequest":
        if (self.tracks is None) == (self.files is None):
            raise ValueError("Manda tracks o files, solo uno.")
        return self


class OriginRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: str = Field(min_length=1, max_length=80)


class FormatPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    formato: str = Field(max_length=500)


class RuleAddition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: Literal["riders", "sentai", "hololive", "origenes"]
    nombre: str = Field(min_length=1, max_length=80)
    alias: list[naming.Name] = Field(default_factory=list, max_length=50)


class IgnoreSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: naming.Name
    alias: list[naming.Name] = Field(default_factory=list, max_length=50)


class LocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["track", "local", "export", "rename"]
    id: str = Field(min_length=1, max_length=300)


class FlacIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=safety.MAX_JOB_ITEMS)


class FlacFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=64)
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    album_artist: Optional[str] = None
    comment: Optional[str] = None
    video_id: Optional[str] = Field(None, pattern=flac.VIDEO_ID_RE.pattern)
    cover_id: Optional[str] = Field(None, pattern=flac.COVER_ID_RE.pattern)


class FlacRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[FlacFile] = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _channel_payload(row: dict) -> dict:
    return {
        "channel": row.get("channel"),
        "channel_url": safety.http_url(row.get("channel_url")),
        "channel_avatar": safety.http_url(row.get("channel_avatar")),
    }


def _job_payload(job: dict) -> dict:
    return {
        "id": job["id"],
        "type": job["type"],
        "status": job["status"],
        "created_at": job["created_at"],
        "finished_at": job["finished_at"],
        "total": job["total"],
        "done": job["done"],
        "failed": job["failed"],
        "retry_of": job.get("retry_of"),
        "retries": [_job_payload(retry) for retry in job.get("retries", [])],
    }


def _hide_bound(value: Optional[str], name: str) -> Optional[str]:
    """Normaliza una fecha ISO a UTC con el mismo formato que `created_at`."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise safety.bad_request("invalid_request", f"«{name}» no es una fecha válida.")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class HideFinishedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    before: Optional[str] = None
    after: Optional[str] = None


def _item_payload(item: dict) -> dict:
    return {
        "id": item["id"],
        "position": item["position"],
        "label": item["label"],
        "status": item["status"],
        "progress": item["progress"],
        "track_id": item["track_id"],
        "format": item["format"],
        "output_name": item["output_name"],
        "error": item["error"],
        "error_kind": item.get("error_kind") or "other",
        "error_detail": item.get("error_detail"),
        "dismissed": bool(item.get("dismissed")),
        **_channel_payload(item),
    }


def _genres_payload(track: dict, tag_rows: Any = ()) -> dict:
    raw = track.get("genres")
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        value = []
    genre_list = [str(item) for item in value] if isinstance(value, list) else []
    tags: list[str] = []
    for row in tag_rows:
        tag = row.get("tag")
        if row.get("is_genre") or not tag or tag in tags:
            continue
        tags.append(tag)
        if len(tags) >= genres.MAX_TAGS:
            break
    return {
        "genres": genre_list,
        "tags": tags,
        "genre_source": track.get("genre_source"),
    }


def _track_detail(track: dict, tag_rows: Any = ()) -> dict:
    return {
        "id": track["id"],
        "title": track["title"],
        "artist": track["artist"],
        "album": track["album"],
        "kind": track["kind"],
        "duration": track["duration"],
        "container": track["container"],
        "height": track["height"],
        "has_cover": bool(track["has_cover"]),
        "created_at": track["created_at"],
        "vcodec": track["vcodec"],
        "acodec": track["acodec"],
        "source_url": safety.http_url(track["source_url"]),
        **_channel_payload(track),
        **_genres_payload(track, tag_rows),
    }


def _track_summary(track: dict, tag_rows: Any = ()) -> dict:
    return {
        "id": track["id"],
        "title": track["title"],
        "artist": track["artist"],
        "album": track["album"],
        "kind": track["kind"],
        "duration": track["duration"],
        "container": track["container"],
        "height": track["height"],
        "has_cover": bool(track["has_cover"]),
        "created_at": track["created_at"],
        **_channel_payload(track),
        **_genres_payload(track, tag_rows),
    }


def _clean_label(value: str) -> str:
    """Etiqueta visible: una línea, máximo 300 caracteres; nunca rompe la descarga."""
    return " ".join(str(value).split())[:300]


def _metadata_fields(
    payload: TrackPatch | ExportMetadata,
    names: tuple[str, ...] = ("title", "artist", "album"),
) -> dict:
    values: dict[str, Optional[str]] = {}
    for name in names:
        value = getattr(payload, name)
        if value is not None:
            values[name] = safety.sanitize_metadata(value, name)
    return values


def _get_track(ctx: AppContext, track_id: str) -> dict:
    safety.validate_track_id(track_id)
    track = ctx.db.get_track(track_id)
    if track is None:
        raise not_found("La pista no existe.")
    return track


def _inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if resolved != path or not resolved.is_file():
        raise safety.not_found("El archivo no existe.")
    if not resolved.is_relative_to(root.resolve()):
        raise safety.not_found("El archivo no existe.")
    return resolved


def _location(ctx: AppContext, kind: str, ident: str) -> Path:
    if kind == "local":
        return _inside(ctx.local.root.resolve(), ctx.local.path(ctx.local.relative(ident)))
    if kind == "rename":
        return _inside(ctx.local.root.resolve(), ctx.local.path(ctx.local.relative(ident)))
    if kind == "track":
        track = _get_track(ctx, ident)
        return _inside(
            ctx.data_dir / "biblioteca",
            ctx.data_dir / "biblioteca" / track["id"] / track["file_name"],
        )
    if kind == "export":
        try:
            job_id, item_id = ident.split(":", 1)
            item = ctx.db.get_item(int(item_id))
        except (ValueError, TypeError):
            item = None
        if item is None or item["job_id"] != job_id or not item["output_name"]:
            raise safety.not_found("El archivo exportado no existe.")
        if item.get("output_in") == "musica":
            # La app pudo renombrarlo o pasarlo a FLAC: el registro guarda dónde está ahora.
            rel = ctx.db.export_rel_for_item(item["id"]) or item["output_name"]
            root = ctx.local.root.resolve()
            return _inside(root, root.joinpath(*PurePosixPath(rel).parts))
        return _inside(  # exportaciones antiguas: siguen en exportados/
            ctx.data_dir / "exportados",
            (ctx.data_dir / "exportados").joinpath(*Path(item["output_name"]).parts),
        )
    raise safety.not_found("La ubicación no existe.")


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

def build_router(ctx: AppContext) -> APIRouter:
    router = APIRouter(prefix="/api")
    shared_files = archivos.Coalescer(lambda: archivos.listing(ctx.db, ctx.local, ctx.data_dir))

    @router.post("/analyze")
    def analyze(payload: AnalyzeRequest) -> dict:
        url = validate_url(payload.url)
        if payload.start is not None:
            if not payload.playlist:
                raise safety.bad_request("invalid_range", "El comienzo solo vale al analizar una lista.")
            downloads.playlist_block(payload.start)  # 422 claro si pasa del tope
        return ctx.analyze_with_cookies(url, payload.playlist, payload.start)

    @router.get("/integrations")
    def integrations() -> dict:
        return {"cookies": ctx.cookies.state()}

    # Las cookies entran como bytes (application/octet-stream), nunca como JSON: el manejador de
    # errores de validación devuelve ``exc.errors()``, que podría incluir lo recibido. No hay ninguna
    # ruta que devuelva su contenido, y los mensajes de error son fijos.
    @router.post("/folders/check")
    def check_folders(payload: EmptyRequest) -> dict:
        # Sin rutas en la petición. Es "def": corre en un hilo aparte y un recorrido largo no frena la app.
        try:
            return folders.check(
                ctx.data_dir, ctx.local.root, lambda: len(ctx.db.list_tracks()), desktop=ctx.desktop is not None
            )
        except folders.FoldersBusy:
            raise ApiError(
                409, "folders_busy",
                "Ya se están comprobando tus carpetas. Espera un momento y vuelve a intentarlo.",
            ) from None

    @router.put("/cookies")
    async def put_cookies(request: Request) -> dict:
        body = await request.body()
        try:
            ignored = await run_in_threadpool(ctx.cookies.save, body)
        except CookieError as exc:
            raise ApiError(422, exc.code, exc.message) from None
        except NotSaved:
            raise ApiError(500, "cookies_not_saved", "MD-Time no pudo guardar las cookies.") from None
        return {"cookies": ctx.cookies.state(), "ignored": ignored}

    @router.delete("/cookies")
    async def delete_cookies() -> dict:
        try:
            await run_in_threadpool(ctx.cookies.remove)
        except NotSaved:
            raise ApiError(500, "cookies_not_saved", "MD-Time no pudo quitar las cookies.") from None
        return {"cookies": ctx.cookies.state()}

    @router.post("/channels/avatar")
    def channel_avatar(payload: AvatarRequest) -> dict:
        url = validate_url(payload.url)
        avatar = ctx.db.channel_avatar(url) or ctx.avatars.get(url)
        return {"avatar": safety.http_url(avatar)}

    def favoritos_payload() -> dict:
        items, warning = favoritos.load_favoritos(ctx.data_dir)
        return {"favoritos": items.favoritos, "warning": warning}

    @router.get("/favoritos")
    def get_favoritos() -> dict:
        return favoritos_payload()

    @router.post("/favoritos", status_code=201)
    def add_favorito(payload: FavoritoRequest) -> dict:
        nombre = safety.sanitize_metadata(payload.nombre, "nombre")
        if not nombre:
            raise safety.bad_request("invalid_request", "El nombre no puede estar vacío.")
        url = validate_url(payload.url)
        with ctx.favoritos_lock:
            data, warning = favoritos.load_favoritos(ctx.data_dir)
            if warning:
                raise ApiError(409, "conflict", warning)
            if len(data.favoritos) >= favoritos.MAX_FAVORITOS:
                raise safety.bad_request("invalid_request", "Hay demasiados accesos rápidos.")
            data.favoritos.append(favoritos.Favorito(nombre=nombre, url=url))
            try:
                favoritos.save_favoritos(ctx.data_dir, data)
            except favoritos.FavoritosError as exc:
                raise ApiError(409, "conflict", str(exc)) from None
        return favoritos_payload()

    @router.delete("/favoritos/{index}")
    def delete_favorito(index: int) -> dict:
        with ctx.favoritos_lock:
            data, warning = favoritos.load_favoritos(ctx.data_dir)
            if warning:
                raise ApiError(409, "conflict", warning)
            if index < 0 or index >= len(data.favoritos):
                raise not_found("El acceso rápido no existe.")
            data.favoritos.pop(index)
            try:
                favoritos.save_favoritos(ctx.data_dir, data)
            except favoritos.FavoritosError as exc:
                raise ApiError(409, "conflict", str(exc)) from None
        return favoritos_payload()

    @router.post("/downloads", status_code=202)
    def create_download(payload: DownloadRequest) -> dict:
        with ctx.download_lock:
            fingerprint = _download_fingerprint(payload) if payload.request_id else None
            known = ctx.download_requests.get(payload.request_id) if payload.request_id else None
            if known is not None:
                known_job, known_fingerprint = known
                if known_fingerprint != fingerprint:
                    raise ApiError(
                        409,
                        "request_conflict",
                        "Esa clave de petición ya se usó con otro contenido. No se creó nada; usa una clave nueva.",
                    )
                job = ctx.db.get_job(known_job)
                if job is not None:
                    return {"job_id": known_job, "status": job["status"]}
            result = _create_download(payload)
            if payload.request_id:
                ctx.download_requests[payload.request_id] = (result["job_id"], fingerprint)
                while len(ctx.download_requests) > MAX_DOWNLOAD_REQUESTS:
                    ctx.download_requests.popitem(last=False)
            return result

    def _download_fingerprint(payload: DownloadRequest) -> str:
        """Huella de modo e items (en orden, con sus nombres): distingue una repetición de otra petición."""
        content = {
            "mode": payload.mode,
            "items": [{"url": entry.url, "title": entry.title, "name": entry.name} for entry in payload.items],
        }
        canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _create_download(payload: DownloadRequest) -> dict:
        items = []
        params_items = []
        for position, entry in enumerate(payload.items, start=1):
            url = validate_url(entry.url)
            title = _clean_label(entry.title) if entry.title is not None else url
            name = None
            if entry.name is not None:
                clean = safety.sanitize_metadata(entry.name, "nombre")
                if not clean:
                    raise safety.bad_request("invalid_request", "El nombre está vacío.")
                name = safety.sanitize_file_name(clean)
            items.append(
                {
                    "position": position,
                    "label": name or title or url,
                    "source_url": url,
                    "status": "queued",
                }
            )
            params_items.append({"url": url, "title": entry.title, "name": name})
        job_id = uuid.uuid4().hex
        ctx.db.create_job(
            {
                "id": job_id,
                "type": "download",
                "status": "queued",
                "params": json.dumps({"mode": payload.mode, "items": params_items}),
                "created_at": utc_now(),
            },
            items,
        )
        ctx.jobs.emit_job(job_id)
        ctx.jobs.enqueue(job_id)
        return {"job_id": job_id, "status": "queued"}

    @router.post("/exports", status_code=202)
    def create_export(payload: ExportRequest) -> dict:
        formats = list(dict.fromkeys(payload.formats))
        if len(payload.tracks) * len(formats) > safety.MAX_JOB_ITEMS:
            raise safety.bad_request("invalid_request", "Demasiadas exportaciones a la vez.")
        items: list[dict] = []
        specs: list[dict] = []
        for entry in payload.tracks:
            track = _get_track(ctx, entry.track_id)
            if track["kind"] == "audio" and set(formats) & set(media.VIDEO_FORMATS):
                raise ApiError(409, "conflict", "No se puede exportar video desde una pista de audio.")
            trim = None
            if entry.trim is not None:
                trim = [entry.trim.start, entry.trim.end]
                if not trim[0] < trim[1] <= track["duration"] + 0.05:
                    raise safety.bad_request("invalid_request", "El recorte está fuera de rango.")
            metadata = {key: track[key] for key in ("title", "artist", "album")}
            if entry.metadata is not None:
                metadata.update(
                    _metadata_fields(entry.metadata, ("title", "artist", "album", "genre"))
                )
            base = exports.default_base_name(entry.file_name, metadata)
            for fmt in formats:
                items.append(
                    {"position": len(items) + 1, "label": base, "track_id": track["id"],
                     "format": fmt, "status": "queued"}
                )
                specs.append({"trim": trim, "metadata": metadata, "base_name": base})

        loudness = None
        if payload.loudness is not None and payload.loudness.enabled:
            settings = ctx.db.get_settings()
            if payload.loudness.mode == "manual":
                if payload.loudness.gain_db is None:
                    raise safety.bad_request("invalid_request", "Falta la ganancia manual.")
                loudness = {"mode": "manual", "gain_db": payload.loudness.gain_db}
            else:
                loudness = {
                    "mode": "auto",
                    **{
                        key: settings[key] if value is None else value
                        for key, value in (
                            ("target_lufs", payload.loudness.target_lufs),
                            ("true_peak", payload.loudness.true_peak),
                        )
                    },
                }
        job_id = uuid.uuid4().hex
        ctx.db.create_job(
            {
                "id": job_id,
                "type": "export",
                "status": "queued",
                "params": json.dumps({"items": specs, "loudness": loudness, "cover": payload.cover}),
                "created_at": utc_now(),
            },
            items,
        )
        ctx.jobs.emit_job(job_id)
        ctx.jobs.enqueue(job_id)
        return {"job_id": job_id, "status": "queued"}

    @router.get("/local")
    def list_local() -> dict:
        return ctx.local.scan()

    @router.get("/files")
    def list_files() -> dict:
        """Archivos: música propia y descargas juntas; una descarga ya exportada sale solo exportada."""
        return shared_files()

    @router.post("/local/exports", status_code=202)
    def create_local_export(payload: LocalExportRequest) -> dict:
        files = [ctx.local.relative(ident) for ident in dict.fromkeys(payload.files)]
        items = [
            {"position": position, "label": rel, "status": "queued",
             "format": Path(rel).suffix[1:].lower() if payload.format == "keep" else payload.format}
            for position, rel in enumerate(files, start=1)
        ]
        settings = ctx.db.get_settings()
        if payload.mode == "manual":
            if payload.gain_db is None:
                raise safety.bad_request("invalid_request", "Falta la ganancia manual.")
            volume = {"mode": "manual", "gain_db": payload.gain_db}
        else:
            target = settings["target_lufs"] if payload.target_lufs is None else payload.target_lufs
            volume = {"mode": "auto", "target_lufs": target, "true_peak": settings["true_peak"]}
        job_id = uuid.uuid4().hex
        ctx.db.create_job(
            {
                "id": job_id,
                "type": "export",
                "status": "queued",
                "params": json.dumps({
                    "local": True, "files": files,
                    "loudness": volume,
                }),
                "created_at": utc_now(),
            },
            items,
        )
        ctx.jobs.emit_job(job_id)
        ctx.jobs.enqueue(job_id)
        return {"job_id": job_id, "status": "queued"}

    @router.post("/local/{file_id}/loudness")
    def local_loudness(file_id: str, payload: EmptyRequest) -> dict:
        try:
            return {"lufs": ctx.local.loudness(file_id)}
        except (media.MediaError, safety.SafetyError, OSError) as exc:
            raise ApiError(409, "conflict", safety.shorten_for_error(exc)) from None

    @router.get("/local/{file_id}/media")
    def local_media(file_id: str):
        try:
            path = ctx.local.path(ctx.local.relative(file_id))
            safety.inspect_media(path, "audio")
        except (safety.SafetyError, OSError) as exc:
            raise ApiError(409, "conflict", safety.shorten_for_error(exc)) from None
        return FileResponse(path, media_type=_mime_for(path.name))

    @router.get("/local/{file_id}/peaks")
    def local_peaks(file_id: str) -> dict:
        try:
            return ctx.local.peaks(file_id)
        except (media.MediaError, safety.SafetyError, OSError) as exc:
            raise ApiError(409, "conflict", safety.shorten_for_error(exc)) from None

    @router.get("/flac/files")
    def flac_files(
        q: str = Query("", max_length=safety.MAX_METADATA),
        ext: Optional[list[Literal[flac.LISTED_EXTS]]] = Query(None),
    ) -> dict:
        return ctx.flac.list(q, ext)

    @router.get("/flac/files/{file_id}")
    def flac_tags(file_id: str) -> dict:
        try:
            return ctx.flac.tags(file_id)
        except (safety.SafetyError, OSError) as exc:
            raise ApiError(409, "conflict", safety.shorten_for_error(exc)) from None

    @router.post("/flac/search", status_code=202)
    def flac_search(payload: FlacIds) -> dict:
        stems = [identify.stem_of(ctx.flac.seen(i)[0]) for i in dict.fromkeys(payload.ids)]
        return ctx.identifier.start(stems, "covers")

    @router.get("/flac/search")
    def flac_search_state() -> dict:
        return ctx.identifier.state("covers")

    @router.post("/flac/search/cancel", status_code=202)
    def flac_search_cancel(payload: EmptyRequest) -> dict:
        return ctx.identifier.cancel("covers")

    @router.post("/flac/candidates")
    def flac_candidates(payload: FlacIds) -> dict:
        return {"files": ctx.flac.candidates(ctx._engine(), list(dict.fromkeys(payload.ids)))}

    @router.put("/flac/cover", status_code=201)
    async def flac_cover(request: Request) -> dict:
        cover_id = await run_in_threadpool(ctx.flac.save_upload, await request.body())
        return {"cover_id": cover_id}

    @router.get("/flac/cover/{cover_id}")
    def flac_cover_preview(cover_id: str):
        return FileResponse(ctx.flac.cover_file(cover_id), media_type="image/jpeg")

    @router.post("/flac/jobs", status_code=202)
    def flac_job(payload: FlacRequest) -> dict:
        specs, items = [], []
        for position, entry in enumerate({f.id: f for f in payload.files}.values(), start=1):
            rel, size, mtime = ctx.flac.seen(entry.id)
            fields = {
                name: safety.sanitize_metadata(value, name)
                for name in flac.FIELDS
                if (value := getattr(entry, name)) is not None
            }
            if entry.video_id and entry.cover_id:
                raise safety.bad_request("invalid_request", "Elige una sola portada por archivo.")
            if entry.cover_id:
                ctx.flac.cover_file(entry.cover_id)
            specs.append({
                "rel": rel, "size": size, "mtime_ns": mtime,
                "fields": {k: v for k, v in fields.items() if v},
                "video_id": entry.video_id, "cover_id": entry.cover_id,
            })
            items.append({"position": position, "label": rel, "status": "queued", "format": "flac"})
        needed = flac.estimate_space(specs)
        free = shutil.disk_usage(ctx.local.root).free
        if free < needed:
            raise ApiError(
                409, "insufficient_space",
                f"No hay espacio: hacen falta unos {needed // 1024**2} MB y quedan {free // 1024**2} MB.",
            )
        job_id = uuid.uuid4().hex
        ctx.db.create_job(
            {
                "id": job_id,
                "type": "export",
                "status": "queued",
                # "local" impide renombrar mientras el lote está en marcha.
                "params": json.dumps({"local": True, "flac": True, "files": specs}),
                "created_at": utc_now(),
            },
            items,
        )
        ctx.jobs.emit_job(job_id)
        ctx.jobs.enqueue(job_id)
        return {"job_id": job_id, "status": "queued"}

    @router.post("/locations/open")
    def open_location(payload: LocationRequest) -> dict:
        path = _location(ctx, payload.kind, payload.id)
        try:
            opened = bool(ctx.launcher(path))
        except OSError:
            opened = False
        return {"opened": opened, "path": str(path)}

    def rules_payload() -> dict:
        rules, warning = naming.load_rules(ctx.data_dir)
        return {
            "rules": rules.model_dump(),
            "warning": warning,
            "entries": {
                "riders": naming.listing(catalog.RIDERS, rules.riders),
                "sentai": naming.listing(catalog.SENTAI, rules.sentai),
                "hololive": naming.listing(catalog.HOLOLIVE, rules.hololive),
                "origenes": naming.listing(catalog.ORIGINS, rules.origenes),
            },
        }

    def store_rules(rules: naming.Rules) -> None:
        try:
            naming.save_rules(ctx.data_dir, rules)
        except naming.RulesError as exc:
            raise ApiError(409, "conflict", str(exc)) from None

    @router.get("/rules")
    def get_rules() -> dict:
        return rules_payload()

    @router.post("/rules/preview")
    def preview_format(payload: FormatPreview) -> dict:
        return naming.format_preview(payload.formato)

    @router.put("/rules")
    def put_rules(payload: naming.Rules) -> dict:
        with ctx.rules_lock:
            store_rules(payload)
        return rules_payload()

    @router.post("/rules/channels")
    def remember_channel(payload: ChannelRule) -> dict:
        key = (payload.channel_url or payload.channel or "").strip()
        origin = payload.origin.strip()
        if not key or not origin or safety.sanitize_file_name(origin) != origin:
            raise safety.bad_request("invalid_request", "Falta el canal o el origen no es válido.")
        with ctx.rules_lock:
            rules, _ = naming.load_rules(ctx.data_dir)
            rules.canales[key] = origin
            store_rules(rules)
        return rules_payload()

    @router.post("/rules/origins")
    def remember_origin(payload: OriginRule) -> dict:
        origin = payload.origin.strip()
        if not origin or safety.sanitize_file_name(origin) != origin:
            raise safety.bad_request("invalid_request", "El origen no es válido.")
        with ctx.rules_lock:
            rules, _ = naming.load_rules(ctx.data_dir)
            if not naming.Engine(rules).parse_origin(origin):
                rules.origenes.append(naming.Entry(nombre=origin))
                store_rules(rules)
        return rules_payload()

    @router.get("/rules/suggestions")
    def rule_suggestions() -> dict:
        rules, _ = naming.load_rules(ctx.data_dir)
        stems = (PurePosixPath(f["name"]).stem for f in ctx.local.scan()["files"])
        return {"suggestions": suggestions.suggest(stems, rules)}

    @router.post("/rules/suggestions/ignore")
    def ignore_suggestion(payload: IgnoreSuggestion) -> dict:
        with ctx.rules_lock:
            rules, _ = naming.load_rules(ctx.data_dir)
            new = [
                n for n in dict.fromkeys([payload.nombre, *payload.alias])
                if n not in rules.ignoradas
            ]
            if new:
                rules.ignoradas.extend(new)
                store_rules(rules)
        return rules_payload()

    @router.post("/rules/entries")
    def add_rule(payload: RuleAddition) -> dict:
        nombre = payload.nombre.strip()
        if not nombre or safety.sanitize_file_name(nombre) != nombre:
            raise safety.bad_request("invalid_request", "El nombre no es válido.")
        alias = [a.strip() for a in payload.alias if a.strip() and a.strip() != nombre]
        with ctx.rules_lock:
            rules, _ = naming.load_rules(ctx.data_dir)
            getattr(rules, payload.group).append(naming.Entry(nombre=nombre, alias=alias))
            store_rules(rules)
        return rules_payload()

    # -- sugerencias de nombre con IA (opcional, apagada por omisión) -------------------------------
    def ai_payload() -> dict:
        cfg, warning = ctx.ai_config()
        windows = ai_names._is_windows()
        providers = []
        for provider_id, cls in ai_names.PROVIDERS.items():
            found = ctx.ai_availability(cfg, provider_id)
            providers.append({
                "id": provider_id, "label": cls.label,
                "installed": found.installed if found else None,
                "version": found.version if found else "",
                "reason": found.reason if found else "sin comprobar",
            })
        payload = {
            "enabled": cfg["enabled"], "provider": cfg["provider"], "model": cfg["model"],
            "style_examples": cfg["style_examples"], "warning": warning, "providers": providers,
            "windows": windows,
        }
        if windows:
            payload.update(runner=cfg["runner"], wsl_distro=cfg["wsl_distro"],
                           wsl_distros=ai_names.cached_wsl_distros())
        return payload

    @router.get("/ai")
    def get_ai() -> dict:
        return ai_payload()

    @router.put("/ai")
    def put_ai(payload: AiSettings) -> dict:
        cfg, _ = ctx.ai_config()
        cfg.update(payload.model_dump(exclude_none=True))
        try:
            config_module.save_ai_config(cfg, ai_names.PROVIDERS)
        except ValueError:
            raise safety.bad_request("invalid_request", "Los ajustes de IA no son válidos.") from None
        except OSError:
            raise ApiError(500, "ai_not_saved", "MD-Time no pudo guardar los ajustes de IA.") from None
        return ai_payload()

    @router.post("/ai/check")
    def check_ai(payload: EmptyRequest) -> dict:
        """«Comprobar»: acción explícita; sí vuelve a llamar a ``wsl.exe`` y a los CLIs."""
        cfg, _ = ctx.ai_config()
        if ai_names._is_windows():
            ai_names.list_wsl_distros()
        for provider_id in ai_names.PROVIDERS:
            ctx.ai_availability(cfg, provider_id, force=True)
        return ai_payload()

    @router.post("/names/ai", status_code=202)
    def ai_names_start(payload: AiNamesRequest) -> dict:
        cfg, _ = ctx.ai_config()
        if not cfg["enabled"]:
            raise ApiError(409, "ai_disabled", "Las sugerencias con IA están apagadas en Ajustes.")
        if ctx.ai_runner.state()["status"] == "running":
            raise ApiError(409, "conflict", "Ya hay una operación de IA en marcha.")
        rules, _ = naming.load_rules(ctx.data_dir)
        engine = naming.Engine(rules)
        rows: list[tuple[str, dict]] = []
        if payload.tracks is not None:
            for track_id in dict.fromkeys(payload.tracks):
                track = _get_track(ctx, track_id)
                proposal = engine.propose(naming.Signals(
                    title=track["title"], channel=track["channel"] or "",
                    channel_url=track["channel_url"] or "", artist=track["artist"] or "",
                    tags=tuple(json.loads(track["tags"] or "[]")), description=track["description"] or "",
                ))
                rows.append((track["id"], {
                    "title": track["title"], "channel": track["channel"], "artist": track["artist"],
                    "tags": json.loads(track["tags"] or "[]"),
                    "rule_name": safety.sanitize_file_name(proposal.name), "rule_origin": proposal.origin or "",
                }))
        else:
            for file_id, stem in ctx.renamer.known_stems(payload.files or []):
                proposal = engine.propose(naming.Signals(title=stem))
                rows.append((file_id, {
                    "title": stem, "rule_name": safety.sanitize_file_name(proposal.name),
                    "rule_origin": proposal.origin or "",
                }))
            if not rows:
                raise ApiError(409, "conflict", "Analiza la carpeta de nuevo.")
        provider = ctx.ai_provider(cfg)
        found = provider.available() if provider is not None else None
        if found is None or not found.installed:
            reason = found.reason if found else "proveedor desconocido"
            raise ApiError(409, "ai_unavailable", f"No puedo usar {provider.label if provider else 'la IA'}: {reason}.")
        return ctx.ai_runner.start(provider, rows, cfg["style_examples"])

    @router.get("/names/ai")
    def ai_names_state() -> dict:
        return ctx.ai_runner.state()

    @router.post("/names/ai/cancel", status_code=202)
    def ai_names_cancel(payload: EmptyRequest) -> dict:
        return ctx.ai_runner.cancel()

    @router.post("/names/identify", status_code=202)
    def identify_names(payload: IdentifyRequest) -> dict:
        stems = ctx.renamer.stems(payload.ids)
        if not stems:
            raise ApiError(409, "conflict", "Analiza la carpeta de nuevo.")
        return ctx.identifier.start(stems)

    @router.get("/names/identify")
    def identify_state() -> dict:
        return ctx.identifier.state()

    @router.post("/names/identify/cancel", status_code=202)
    def cancel_identify(payload: EmptyRequest) -> dict:
        return ctx.identifier.cancel()

    @router.post("/recommendations")
    def start_recommendations(payload: RecommendRequest, response: Response) -> dict:
        """Música parecida con el Mix de YouTube. Solo se muestra: no crea trabajos ni descarga."""
        if payload.scope == "library" and payload.id is not None:
            raise safety.bad_request("invalid_request", "La biblioteca no lleva id.")
        key, seeds = recommend.resolve(ctx.db, payload.scope, payload.id)
        ident = None if payload.scope == "library" else payload.id
        if not payload.refresh:
            cached = ctx.recommender.cached_done(payload.scope, ident)
            if cached is not None:
                return cached
        response.status_code = 202
        return ctx.recommender.start(payload.scope, ident, key, seeds)

    @router.get("/recommendations")
    def recommendations_state(
        scope: Optional[Literal["track", "job", "library"]] = None, id: Optional[str] = Query(None, max_length=64)
    ) -> dict:
        return ctx.recommender.state(scope, None if scope == "library" else id)

    @router.post("/recommendations/cancel", status_code=202)
    def cancel_recommendations(payload: EmptyRequest) -> dict:
        return ctx.recommender.cancel()

    @router.post("/names/propose")
    def propose_names(payload: ProposeRequest) -> dict:
        tracks = [_get_track(ctx, track_id) for track_id in dict.fromkeys(payload.tracks)]
        rules, warning = naming.load_rules(ctx.data_dir)
        engine = naming.Engine(rules)
        proposals = []
        for track in tracks:
            channel = track["channel"] or ""
            artist = track["artist"] or ""
            proposal = engine.propose(naming.Signals(
                title=track["title"],
                channel=channel,
                channel_url=track["channel_url"] or "",
                artist=artist,
                tags=tuple(json.loads(track["tags"] or "[]")),
                description=track["description"] or "",
                playlist=payload.playlist or "",
            ))
            proposals.append({
                "track_id": track["id"], "title": track["title"],
                "proposed": safety.sanitize_file_name(proposal.name),
                "origin": proposal.origin, "status": proposal.status,
                "changes": proposal.changes, "reason": proposal.reason,
                **_channel_payload(track),
            })
        return {"warning": warning, "proposals": proposals}

    @router.post("/names/preview")
    def preview_names(payload: PreviewRequest) -> dict:
        """Nombres propuestos para datos sueltos (Link), sin pistas de la biblioteca."""
        rules, warning = naming.load_rules(ctx.data_dir)
        engine = naming.Engine(rules)
        previews = []
        for entry in payload.items:
            proposal = engine.propose(naming.Signals(
                title=entry.title,
                channel=entry.channel or "",
                channel_url=entry.channel_url or "",
                artist=entry.artist or "",
                playlist=entry.playlist or "",
                n=entry.n,
            ))
            previews.append({
                "proposed": safety.sanitize_file_name(proposal.name),
                "origin": proposal.origin, "status": proposal.status,
                "reason": proposal.reason,
            })
        return {"warning": warning, "previews": previews}

    def no_local_export() -> None:
        """Renombrar mientras se exporta dejaría el trabajo sin sus archivos."""
        if any(json.loads(job["params"]).get("local") for job in ctx.db.active_jobs()):
            raise ApiError(409, "conflict", "Espera a que termine la exportación de tu música.")

    def name_report(operation: str) -> tuple[str, Any]:
        operation_id = uuid.uuid4().hex

        def report(done: int, total: int) -> None:
            ctx.bus.publish(
                "name",
                {
                    "operation_id": operation_id,
                    "operation": operation,
                    "done": done,
                    "total": total,
                    "progress": done / total if total else 1.0,
                },
            )

        return operation_id, report

    @router.post("/names/analyze")
    def analyze_names(payload: EmptyRequest) -> dict:
        _, report = name_report("analyze")
        return ctx.renamer.analyze(report)

    @router.post("/names/apply")
    def apply_names(payload: RenameRequest) -> dict:
        no_local_export()
        choices = {choice.id: choice.name for choice in payload.files}
        _, report = name_report("apply")
        return ctx.renamer.apply(list(choices.items()), report)

    @router.get("/names/last")
    def last_names() -> dict:
        return {"undo": ctx.renamer.last_batch()}

    @router.post("/names/undo")
    def undo_names(payload: EmptyRequest) -> dict:
        no_local_export()
        _, report = name_report("undo")
        return ctx.renamer.undo(report)

    @router.get("/settings")
    def get_settings() -> dict:
        return {"data_dir": str(ctx.data_dir), **ctx.db.get_settings()}

    @router.patch("/settings")
    def patch_settings(payload: SettingsPatch) -> dict:
        ctx.db.set_settings(payload.model_dump(exclude_none=True))
        return get_settings()

    @router.get("/jobs")
    def list_jobs(limit: int = Query(50, ge=1, le=500)) -> list[dict]:
        return [_job_payload(job) for job in ctx.db.list_job_groups(limit)]

    @router.post("/jobs/hide-finished")
    def hide_finished_jobs(payload: HideFinishedRequest) -> dict:
        """Quita del historial los trabajos terminados (con `after` y `before`, un solo día)."""
        ids = ctx.db.hideable_roots(
            _hide_bound(payload.after, "after"), _hide_bound(payload.before, "before")
        )
        hidden = 0
        for root_id in ids:
            family = ctx.db.family_ids(root_id) or []
            hidden += 1 if ctx.db.hide_jobs([job["id"] for job in family]) else 0
        return {"hidden": hidden}

    @router.post("/jobs/{job_id}/hide")
    def hide_job(job_id: str) -> dict:
        """Quita un trabajo (y sus reintentos) de la lista; no borra pistas ni archivos."""
        family = ctx.db.family_ids(job_id)
        if family is None:
            raise not_found("El trabajo no existe.")
        if any(job["status"] in ("queued", "running") for job in family):
            raise ApiError(409, "conflict", "El trabajo sigue en curso.")
        return {"hidden": ctx.db.hide_jobs([job["id"] for job in family])}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = ctx.db.get_job(job_id)
        if job is None:
            raise not_found("El trabajo no existe.")
        payload = _job_payload(job)
        payload["items"] = [_item_payload(item) for item in ctx.db.list_items(job_id)]
        return payload

    @router.post("/jobs/{job_id}/cancel", status_code=202)
    def cancel_job(job_id: str) -> dict:
        return ctx.jobs.cancel(job_id)

    @router.post("/jobs/{job_id}/retry", status_code=202)
    def retry_job(job_id: str, payload: Optional[JobItemsRequest] = None) -> dict:
        """Copia los elementos con error a un trabajo nuevo, sin la petición original."""
        job = ctx.db.get_job(job_id)
        if job is None:
            raise not_found("El trabajo no existe.")
        try:
            params = json.loads(job["params"])
        except (TypeError, ValueError):
            params = {}
        if params.get("flac"):
            raise ApiError(409, "conflict", "Los lotes de FLAC y portadas no se pueden reintentar.")
        failed = [
            item
            for item in ctx.db.list_items(job_id)
            if item["status"] == "failed" and not item["dismissed"]
        ]
        if payload is not None and payload.item_ids:
            wanted = set(payload.item_ids)
            selected = [item for item in failed if item["id"] in wanted]
            if len(selected) != len(wanted):
                raise safety.bad_request(
                    "invalid_request",
                    "Algún elemento no pertenece a este trabajo o no tiene error.",
                )
        else:
            selected = failed
        if not selected:
            raise safety.bad_request("invalid_request", "El trabajo no tiene errores que reintentar.")
        selected.sort(key=lambda item: item["position"])
        if len(selected) > safety.MAX_JOB_ITEMS:
            raise safety.bad_request("invalid_request", "Demasiados elementos para un solo trabajo.")

        new_params = {key: value for key, value in params.items() if key not in ("items", "files")}
        new_items: list[dict] = []
        if params.get("local"):
            files = params.get("files") or []
            kept = []
            for position, item in enumerate(selected, start=1):
                index = item["position"] - 1
                if index < 0 or index >= len(files):
                    raise ApiError(409, "conflict", "El trabajo no se puede reconstruir.")
                kept.append(files[index])
                new_items.append({
                    "position": position, "label": item["label"], "status": "queued",
                    "format": item["format"],
                })
            new_params["files"] = kept
        elif job["type"] == "export":
            specs = params.get("items") or []
            kept = []
            for position, item in enumerate(selected, start=1):
                index = item["position"] - 1
                if index < 0 or index >= len(specs):
                    raise ApiError(409, "conflict", "El trabajo no se puede reconstruir.")
                kept.append(specs[index])
                new_items.append({
                    "position": position, "label": item["label"], "status": "queued",
                    "track_id": item["track_id"], "format": item["format"],
                })
            new_params["items"] = kept
        else:
            sources = params.get("items") or []
            kept = []
            for position, item in enumerate(selected, start=1):
                if not item["source_url"]:
                    raise ApiError(409, "conflict", "El trabajo no se puede reconstruir.")
                url = validate_url(item["source_url"])
                index = item["position"] - 1
                raw = sources[index] if 0 <= index < len(sources) else {}
                title = raw.get("title") if isinstance(raw, dict) else None
                name = raw.get("name") if isinstance(raw, dict) else None
                kept.append({"url": url, "title": title, "name": name})
                new_items.append({
                    "position": position, "label": item["label"], "source_url": url,
                    "status": "queued",
                })
            new_params["items"] = kept
            new_params.setdefault("mode", "audio")

        new_id = uuid.uuid4().hex
        created = ctx.db.create_retry_job(
            {
                "id": new_id,
                "type": job["type"],
                "status": "queued",
                "params": json.dumps(new_params),
                "created_at": utc_now(),
            },
            new_items,
            job_id,
            [item["id"] for item in selected],
        )
        if not created:
            raise ApiError(409, "conflict", "Esos errores ya se reintentaron.")
        ctx.jobs.emit_job(new_id)
        ctx.jobs.enqueue(new_id)
        return {"job_id": new_id, "status": "queued"}

    @router.post("/jobs/{job_id}/dismiss")
    def dismiss_job(job_id: str, payload: JobItemsRequest) -> dict:
        """Marca errores como vistos; el elemento y su trabajo no cambian de estado."""
        if ctx.db.get_job(job_id) is None:
            raise not_found("El trabajo no existe.")
        if not payload.item_ids:
            raise safety.bad_request("invalid_request", "Faltan los elementos que descartar.")
        known = {
            item["id"] for item in ctx.db.list_items(job_id) if item["status"] == "failed"
        }
        if not set(payload.item_ids) <= known:
            raise safety.bad_request(
                "invalid_request",
                "Algún elemento no pertenece a este trabajo o no tiene error.",
            )
        return {"dismissed": ctx.db.dismiss_items(job_id, payload.item_ids)}

    @router.get("/events", response_class=EventSourceResponse)
    async def events():
        loop = asyncio.get_running_loop()
        channel = ctx.bus.subscribe(loop)
        try:
            for job in ctx.db.active_jobs():
                yield ServerSentEvent(
                    event="job",
                    data={
                        "job_id": job["id"],
                        "type": job["type"],
                        "status": job["status"],
                        "total": job["total"],
                        "done": job["done"],
                        "failed": job["failed"],
                    },
                )
            while True:
                event, data = await channel.get()
                yield ServerSentEvent(event=event, data=data)
        finally:
            ctx.bus.unsubscribe(channel)

    @router.post("/genres/fill")
    def fill_genres(payload: GenresFillRequest) -> dict:
        """Recalcula géneros y tags con los datos de YouTube ya guardados (sin red)."""
        if payload.track_ids is None:
            tracks = ctx.db.tracks_for_genres(force=payload.force)
        else:
            tracks = [
                _get_track(ctx, track_id) for track_id in dict.fromkeys(payload.track_ids)
            ]
            tracks = [
                track for track in tracks
                if track.get("genre_source") != "user"
                and (payload.force or not ctx.db.get_track_genres(track["id"]))
            ]
        updated = 0
        without_genre = 0
        for track in tracks:
            track_id = track["id"]
            found = genres.youtube_for_track(
                source_meta=track.get("source_meta"),
                tags=track.get("tags"),
                title=track.get("title"),
                artist=track.get("artist"),
                album=track.get("album"),
                channel=track.get("channel"),
            )
            before_genres = ctx.db.get_track_genres(track_id)
            new_genres = list(found.genres)
            if payload.force and not new_genres:
                new_genres = before_genres  # no borres lo que ya hubiera
            before_tags = sorted(
                (row["tag"], row["source"], row["weight"], row["is_genre"])
                for row in ctx.db.get_track_tags(track_id)
            )
            rows = [
                {"tag": row.tag, "source": row.source, "weight": row.weight,
                 "is_genre": row.is_genre}
                for row in found.rows
            ]
            after_tags = sorted(
                (row["tag"], row["source"], row["weight"], row["is_genre"])
                for row in rows
            )
            wrote = ctx.db.set_track_genres_and_tags(
                track_id, new_genres, "auto", rows, only_if_not_user=True
            )
            if wrote and (new_genres != before_genres or after_tags != before_tags):
                updated += 1
            if not new_genres:
                without_genre += 1
        return {"total": len(tracks), "updated": updated, "without_genre": without_genre}

    @router.get("/tracks")
    def list_tracks(
        q: Optional[str] = None,
        kind: Optional[Literal["audio", "video"]] = None,
    ) -> list[dict]:
        if q:
            q = safety.sanitize_metadata(q, "q") or None
        tracks = ctx.db.list_tracks(q, kind)
        tag_map = ctx.db.tags_for_tracks([track["id"] for track in tracks])
        return [_track_summary(track, tag_map.get(track["id"], ())) for track in tracks]

    def detail(track_id: str) -> dict:
        track = _get_track(ctx, track_id)
        payload = _track_detail(track, ctx.db.get_track_tags(track_id))
        user_cover = safety.track_file(ctx.data_dir, track_id, "cover-user.jpg")
        payload["has_user_cover"] = user_cover.is_file()
        return payload

    @router.get("/tracks/{track_id}")
    def get_track(track_id: str) -> dict:
        return detail(track_id)

    @router.patch("/tracks/{track_id}")
    def patch_track(track_id: str, payload: TrackPatch) -> dict:
        _get_track(ctx, track_id)
        values = _metadata_fields(payload)
        if values:
            ctx.db.update_track(track_id, **values)
        if "genres" in payload.model_fields_set:
            if payload.genres is None:
                track = ctx.db.get_track(track_id) or {}
                found = genres.youtube_for_track(
                    source_meta=track.get("source_meta"),
                    tags=track.get("tags"),
                    title=track.get("title"),
                    artist=track.get("artist"),
                    album=track.get("album"),
                    channel=track.get("channel"),
                )
                kept = [
                    {key: row[key] for key in ("tag", "source", "weight", "is_genre")}
                    for row in ctx.db.get_track_tags(track_id)
                    if row["source"] != "youtube"
                ]
                rows = [
                    {"tag": row.tag, "source": row.source, "weight": row.weight,
                     "is_genre": row.is_genre}
                    for row in found.rows
                ]
                ctx.db.set_track_genres_and_tags(track_id, found.genres, "auto", kept + rows)
            else:
                try:
                    clean = genres.sanitize_user_genres(payload.genres)
                except ValueError as exc:
                    raise safety.bad_request("invalid_request", str(exc)) from None
                ctx.db.set_track_genres(track_id, clean, "user")
        return detail(track_id)

    @router.delete("/tracks/{track_id}", status_code=204)
    def delete_track(track_id: str) -> Response:
        _get_track(ctx, track_id)
        folder = safety.track_dir(ctx.data_dir, track_id)
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        ctx.db.delete_track(track_id)
        return Response(status_code=204)

    @router.get("/tracks/{track_id}/media")
    def track_media(track_id: str):
        track = _get_track(ctx, track_id)
        path = safety.track_file(ctx.data_dir, track_id, track["file_name"])
        if not path.is_file():
            raise not_found("El archivo no existe.")
        return FileResponse(path, media_type=_mime_for(track["file_name"]))

    @router.get("/tracks/{track_id}/cover")
    def track_cover(track_id: str):
        _get_track(ctx, track_id)
        folder = safety.track_dir(ctx.data_dir, track_id)
        for name in ("cover-user.jpg", "cover.jpg"):
            path = safety.track_file(ctx.data_dir, track_id, name)
            if path.is_file():
                return FileResponse(  # la portada puede cambiar en la misma URL
                    path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"}
                )
        raise not_found("La pista no tiene portada.")

    def save_cover(track_id: str, data: bytes) -> dict:
        _get_track(ctx, track_id)
        ext = safety.image_extension(data)
        if ext is None or len(data) > safety.MAX_COVER_BYTES:
            raise safety.bad_request("invalid_request", "La portada debe ser JPG, PNG o WebP de hasta 5 MB.")
        work = ctx.data_dir / "tmp" / f"cover-{uuid.uuid4().hex}"
        work.mkdir(parents=True)
        try:
            source = work / f"subida.{ext}"
            source.write_bytes(data)
            try:
                converted = safety.convert_thumbnail(source, work / "cover.jpg", safety.COVER_SCALE)
            except safety.SafetyError:
                raise safety.bad_request("invalid_request", "No se pudo leer la imagen (máximo 4096×4096).") from None
            os.replace(converted, safety.track_file(ctx.data_dir, track_id, "cover-user.jpg"))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        ctx.db.update_track(track_id, has_cover=1)
        return detail(track_id)

    @router.put("/tracks/{track_id}/cover")
    async def put_cover(track_id: str, request: Request) -> dict:
        # El middleware ya limitó Content-Length antes de leer el cuerpo.
        return await run_in_threadpool(save_cover, track_id, await request.body())

    @router.delete("/tracks/{track_id}/cover")
    def delete_cover(track_id: str) -> dict:
        _get_track(ctx, track_id)
        safety.track_file(ctx.data_dir, track_id, "cover-user.jpg").unlink(missing_ok=True)
        original = safety.track_file(ctx.data_dir, track_id, "cover.jpg")
        ctx.db.update_track(track_id, has_cover=int(original.is_file()))
        return detail(track_id)

    @router.post("/tracks/{track_id}/loudness")
    def track_loudness(track_id: str, payload: EmptyRequest) -> dict:
        track = _get_track(ctx, track_id)
        path = safety.track_file(ctx.data_dir, track_id, track["file_name"])
        if not path.is_file():
            raise not_found("El archivo no existe.")
        try:
            return {"lufs": ctx.local.loudness_of(f"track:{track_id}", path)}
        except (media.MediaError, safety.SafetyError, OSError) as exc:
            raise ApiError(409, "conflict", safety.shorten_for_error(exc)) from None

    @router.get("/tracks/{track_id}/peaks")
    def track_peaks(track_id: str) -> dict:
        track = _get_track(ctx, track_id)
        source = safety.track_file(ctx.data_dir, track_id, track["file_name"])
        if not source.is_file():
            raise not_found("El archivo no existe.")
        cache = safety.track_file(ctx.data_dir, track_id, "peaks.json")

        def cached() -> Optional[dict]:
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            return data if "peak_db" in data else None  # caché sin pico: se rehace

        # Una onda ya guardada no espera a la que se esté calculando.
        if found := cached():
            return found
        with ctx.peaks_lock:
            if found := cached():
                return found
            try:
                wave = media.peaks(source, track["duration"])
            except media.MediaError as exc:
                raise ApiError(409, "conflict", str(exc)) from None
            result = {"duration": track["duration"], **wave}
            partial = cache.with_name("peaks.json.tmp")
            partial.write_text(json.dumps(result), encoding="utf-8")
            os.replace(partial, cache)
        return result

    return router


# ---------------------------------------------------------------------------
# Errores y middleware
# ---------------------------------------------------------------------------

def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return JSONResponse(status_code=status, content=body)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(
            422,
            "invalid_request",
            "El cuerpo no cumple el esquema.",
            jsonable_encoder(exc.errors()),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith("/api/"):
            code = "not_found" if exc.status_code == 404 else "http_error"
            message = exc.detail if isinstance(exc.detail, str) else "Error HTTP."
            return _error(exc.status_code, code, message)
        return Response(status_code=exc.status_code)


def register_security_middleware(app: FastAPI) -> None:
    def secure_headers(response: Response) -> Response:
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.middleware("http")
    async def security(request: Request, call_next):
        path = request.url.path
        is_cookies = path == "/api/cookies" and request.method in {"PUT", "DELETE"}
        is_cover = request.method == "PUT" and (
            path == "/api/flac/cover"
            or (path.startswith("/api/tracks/") and path.endswith("/cover"))
        )
        if path.startswith("/api/") and request.headers.get("sec-fetch-site") in {
            "cross-site", "same-site",
        }:
            return secure_headers(_error(403, "bad_origin", "La petición viene de otra web."))
        ctx = request.app.state.ctx
        # Salir o cambiar de carpetas: como las cookies, solo la propia página.
        is_ai = path in AI_ORIGIN_PATHS and request.method in {"PUT", "POST"}
        needs_origin = is_cookies or is_ai or (ctx.desktop is not None and path in desktop.POSTS)
        if ctx.restarting and path.startswith("/api/") and request.method in CHANGING_METHODS:
            return secure_headers(_error(503, "restarting", "MD-Time se está reiniciando."))
        # Tras suspender el equipo, antes de cambiar nada se comprueba que la biblioteca sigue siendo nuestra.
        latido = ctx.latido
        if (
            latido is not None and path.startswith("/api/") and request.method in CHANGING_METHODS
            and (latido.lost or latido.hubo_salto())
            and not await run_in_threadpool(latido.vigente)
        ):
            return secure_headers(_error(503, "library_in_use", "Otro MD-Time está usando la biblioteca."))
        if path.startswith("/api/") and request.method in CHANGING_METHODS:
            origin = request.headers.get("origin")
            # Firefox puede mandar "Origin: null" en la propia app. Sec-Fetch-Site lo pone
            # el navegador y una página ajena no puede falsificarlo.
            same_origin = request.headers.get("sec-fetch-site") == "same-origin"
            if needs_origin:
                # Cookies y app de escritorio: el Origin es obligatorio y propio. Sec-Fetch-Site no lo sustituye;
                # solo sirve para aceptar el "null" que manda Firefox desde la propia app.
                if origin is None:
                    return secure_headers(
                        _error(403, "bad_origin", "Falta el Origin de la petición.")
                    )
                if origin not in ALLOWED_ORIGINS and not (origin == "null" and same_origin):
                    return secure_headers(
                        _error(403, "bad_origin", "El Origin de la petición no está permitido.")
                    )
            elif not same_origin and origin is not None and origin not in ALLOWED_ORIGINS:
                return secure_headers(
                    _error(403, "bad_origin", "El Origin de la petición no está permitido.")
                )
            # La portada exige Origin propio (o la misma app según el navegador).
            if is_cover and origin is None and not same_origin:
                return secure_headers(_error(403, "bad_origin", "Falta el Origin de la petición."))
            if request.method in BODY_METHODS:
                # Van como bytes (sin multipart ni JSON). El tipo se compara completo.
                expected = (
                    COOKIES_TYPE if is_cookies else COVER_TYPES if is_cover else ("application/json",)
                )
                media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type not in expected:
                    return secure_headers(
                        _error(415, "bad_content_type", f"Se esperaba {' o '.join(expected)}.")
                    )
            # H8: sin Content-Length no se puede aplicar el límite antes de leer.
            if "transfer-encoding" in request.headers:
                return secure_headers(_error(411, "length_required", "Falta Content-Length."))
            try:
                length = int(request.headers.get("content-length", 0))
            except ValueError:
                length = safety.MAX_COVER_BYTES + 1
            limit = (
                AI_MAX_BYTES if is_ai else COOKIES_MAX_BYTES if is_cookies
                else safety.MAX_COVER_BYTES if is_cover else MAX_JSON_BYTES
            )
            if is_cookies and request.method == "DELETE" and length:
                return secure_headers(_error(422, "invalid_request", "Esta petición no lleva cuerpo."))
            if length > limit:
                return secure_headers(
                    _error(422, "invalid_request", f"El cuerpo supera {limit // 1024**2} MB." if limit >= 1024**2 else f"El cuerpo supera {limit // 1024} KB.")
                )
        try:
            response = await call_next(request)
        except Exception:
            # Un 500 no manejado sale por ServerErrorMiddleware, fuera de este: sin esto
            # perdería CORP y nosniff. El detalle queda en el registro, no en la respuesta.
            logging.getLogger("uvicorn.error").exception(
                "Excepción no controlada en %s %s", request.method, path
            )
            response = _error(500, "internal_error", "Error interno.")
        secure_headers(response)
        if not path.startswith("/api/"):
            response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            # Siempre revalidar: tras recompilar no debe quedar un index.html viejo.
            response.headers["Cache-Control"] = "no-cache"
        return response

    # Por fuera de todo (también de los errores de arriba): nada de esto se guarda en cachés.
    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path in NO_STORE_PATHS:
            response.headers["Cache-Control"] = "no-store"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    ctx: AppContext = app.state.ctx
    try:
        ctx.startup()
    except BaseException:
        ctx.release_library()
        raise
    try:
        yield
    finally:
        ctx.close()

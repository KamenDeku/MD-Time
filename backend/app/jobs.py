"""Hilo único de trabajos, bus de eventos y finalización de pistas.

Un solo ``threading.Thread`` con ``queue.Queue`` ejecuta los trabajos de uno en
uno y los elementos de cada trabajo en orden. El estado vive en SQLite; el bus
en memoria entrega los eventos a cada cliente SSE con
``loop.call_soon_threadsafe``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import queue
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from yt_dlp.utils import DownloadCancelled

from . import cookies as cookie_store
from . import exports, flac, genres, local, media, musicout, safety
from .db import Database, utc_now
from .safety import ApiError, MediaInfo, SafetyError, chmod_readonly, not_found, sanitize_metadata

MAX_ERROR = 300
# Espera entre descargas del mismo trabajo tras avisos anti-bots (segundos).
BOT_PAUSE_BASE = 5.0
BOT_PAUSE_MAX = 60.0
logger = logging.getLogger("musica.jobs")


@dataclass
class ItemSpec:
    job_id: str
    item_id: int
    url: str
    title: Optional[str]
    mode: str = "audio"
    name: Optional[str] = None  # nombre elegido por el usuario (ya saneado)
    use_cookies: bool = False  # el descargador usa una copia temporal de las cookies


@dataclass
class DownloadResult:
    """Resultado de un elemento: pista nueva, duplicado o datos de la pista."""

    duplicate: bool = False
    track_id: Optional[str] = None
    kind: Optional[str] = None
    extractor: Optional[str] = None
    source_id: Optional[str] = None
    source_url: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    channel: Optional[str] = None
    channel_url: Optional[str] = None
    description: Optional[str] = None
    tags: tuple[str, ...] = ()
    source_meta: Optional[dict] = None  # track, artist, album, release_year, genres, categories
    media: Optional[MediaInfo] = None
    cover: Optional[Path] = None


Report = Callable[..., None]
FindExisting = Callable[[str, str, str], Optional[str]]
Downloader = Callable[[ItemSpec, Report, threading.Event, FindExisting], DownloadResult]


def shorten(text: Any, limit: int = MAX_ERROR) -> str:
    return safety.clean_error_text(text or "Error desconocido", limit) or "Error desconocido"


class EventBus:
    """Suscriptores SSE; publicar es seguro desde cualquier hilo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        channel: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.append((loop, channel))
        return channel

    def unsubscribe(self, channel: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = [pair for pair in self._subscribers if pair[1] is not channel]

    def publish(self, event: str, payload: dict) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for loop, channel in subscribers:
            try:
                loop.call_soon_threadsafe(channel.put_nowait, (event, payload))
            except RuntimeError:
                self.unsubscribe(channel)


class JobManager:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        data_dir: Path,
        downloader: Downloader,
        avatar_of: Callable[[str], Optional[str]] = lambda url: None,
        library: Optional[local.LocalLibrary] = None,
        converter: Optional[flac.FlacService] = None,
        cookies: Optional[cookie_store.Cookies] = None,
    ) -> None:
        self.db = db
        self.bus = bus
        self.data_dir = Path(data_dir)
        self.downloader = downloader
        self.avatar_of = avatar_of
        self.library = library
        self.converter = converter
        self.cookies = cookies
        self._queue: queue.Queue[Optional[str]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._stopping = False

    # -- ciclo de vida ------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopping = False
            self._thread = threading.Thread(target=self._run_forever, name="musica-jobs", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Pide parar sin esperar. Sin candado: puede llamarse desde dentro de una consulta a la base."""
        self._stopping = True
        for flag in list(self._cancel_flags.values()):
            flag.set()
        self._queue.put(None)

    def close(self) -> None:
        with self._lock:  # que ningún trabajo registre su bandera a medias
            self.stop()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=10)

    def enqueue(self, job_id: str) -> None:
        self.start()
        self._queue.put(job_id)

    # -- eventos ------------------------------------------------------------
    def emit_job(self, job_id: str) -> None:
        job = self.db.get_job(job_id)
        if job is None:
            return
        self.bus.publish(
            "job",
            {
                "job_id": job["id"],
                "type": job["type"],
                "status": job["status"],
                "total": job["total"],
                "done": job["done"],
                "failed": job["failed"],
            },
        )

    def _emit_item(self, item: dict, **fields: Any) -> None:
        payload = {
            "job_id": item["job_id"],
            "item_id": item["id"],
            "position": item["position"],
            "status": item["status"],
        }
        payload.update(fields)
        self.bus.publish("item", payload)

    # -- cancelar -----------------------------------------------------------
    def cancel(self, job_id: str) -> dict:
        cancelled_now = False
        with self._lock:
            job = self.db.get_job(job_id)
            if job is None:
                raise not_found("El trabajo no existe.")
            status = job["status"]
            if status in ("done", "failed", "cancelled"):
                raise ApiError(409, "conflict", "El trabajo ya terminó.")
            flag = self._cancel_flags.get(job_id)
            if status == "queued":
                self.db.cancel_pending_items(job_id)
                self.db.update_job(job_id, status="cancelled", finished_at=utc_now())
                cancelled_now = True
            elif flag is not None:
                flag.set()
            else:
                # El hilo todavía no tomó el trabajo pero ya salió de queued.
                self.db.cancel_pending_items(job_id)
                self.db.update_job(job_id, status="cancelled", finished_at=utc_now())
                cancelled_now = True
        if cancelled_now:
            self.emit_job(job_id)
            for item in self.db.list_items(job_id):
                if item["status"] == "cancelled":
                    self._emit_item(item)
        return {"status": "cancelling"}

    # -- hilo ---------------------------------------------------------------
    def _run_forever(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id is None or self._stopping:
                return
            try:
                self._run_job(job_id)
            except Exception:  # nunca debe morir el hilo
                exc = sys.exc_info()[1]
                logger.error(
                    "trabajo %s falló: %s: %s", job_id, type(exc).__name__,
                    cookie_store.redact(exc),
                )
                try:
                    self.db.update_job(job_id, status="failed", error="error interno", finished_at=utc_now())
                    self.emit_job(job_id)
                except Exception:
                    pass
                shutil.rmtree(self.data_dir / "tmp" / job_id, ignore_errors=True)

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self.db.get_job(job_id)
            if job is None or job["status"] != "queued":
                return
            flag = threading.Event()
            self._cancel_flags[job_id] = flag
            self.db.update_job(job_id, status="running")
        self.emit_job(job_id)
        try:
            params = json.loads(job["params"])
        except (TypeError, ValueError):
            params = {}
        mode = params.get("mode") if params.get("mode") in ("audio", "video") else "audio"
        measurements: dict = {}  # LUFS: una medición por pista y recorte
        bot_streak = 0
        bot_pause = 0.0

        try:
            if params.get("flac"):
                self._recover_originals(job_id)
            for item in self.db.list_items(job_id):
                if item["status"] != "queued":
                    continue
                if flag.is_set():
                    self._cancel_item(item)
                    continue
                if params.get("flac"):
                    self._run_flac_item(job_id, item, flag, params)
                    self.emit_job(job_id)  # "N de M" mientras avanza
                elif params.get("local"):
                    self._run_local_item(job_id, item, flag, params)
                elif job["type"] == "export":
                    self._run_export_item(job_id, item, flag, params, measurements)
                else:
                    if bot_pause > 0:
                        if not self._wait_before_download(item, bot_pause, flag):
                            continue
                    error_kind = self._run_item(
                        job_id, item, flag, mode, self._chosen_name(params, item)
                    )
                    if error_kind == "bot_check":
                        bot_streak += 1
                        bot_pause = min(
                            BOT_PAUSE_BASE * (2 ** (bot_streak - 1)), BOT_PAUSE_MAX
                        )
                    elif error_kind is None:
                        bot_streak = 0
                        bot_pause = 0.0
            self._finish_job(job_id, flag)
        finally:
            with self._lock:
                self._cancel_flags.pop(job_id, None)
            shutil.rmtree(self.data_dir / "tmp" / job_id, ignore_errors=True)

    def _cancel_item(self, item: dict) -> None:
        self.db.update_item(item["id"], status="cancelled")
        item = self.db.get_item(item["id"]) or item
        self._emit_item(item)

    def _wait_before_download(
        self, item: dict, delay: float, flag: threading.Event
    ) -> bool:
        """Pausa antes de la siguiente descarga y lo muestra en el progreso."""
        self.db.update_item(item["id"], status="running")
        item = self.db.get_item(item["id"]) or item
        message = (
            "YouTube pidió verificar que no eres un bot. "
            f"Esperando {delay:g} s antes de seguir."
        )
        self._emit_item(
            item,
            status="running",
            stage="waiting",
            progress=None,
            message=message,
        )
        if flag.wait(delay):
            self._cancel_item(item)
            return False
        return True

    @staticmethod
    def _chosen_name(params: dict, item: dict) -> Optional[str]:
        sources = params.get("items")
        index = item["position"] - 1
        if not isinstance(sources, list) or not 0 <= index < len(sources):
            return None
        raw = sources[index]
        name = raw.get("name") if isinstance(raw, dict) else None
        return name if isinstance(name, str) and name else None

    def _run_item(
        self, job_id: str, item: dict, flag: threading.Event, mode: str,
        name: Optional[str] = None,
    ) -> Optional[str]:
        self.db.update_item(item["id"], status="running")
        item = self.db.get_item(item["id"]) or item
        self._emit_item(item)
        spec = ItemSpec(
            job_id=job_id,
            item_id=item["id"],
            url=item["source_url"] or "",
            title=item["label"],
            mode=mode,
            name=name,
        )
        report = self._progress_reporter(job_id, item)
        cookies = self.cookies
        spec.use_cookies = bool(cookies and cookies.mode == "always" and cookies.usable)
        while True:
            try:
                result = self.downloader(spec, report, flag, self.db.find_track)
                break
            except DownloadCancelled:
                self._cancel_item(item)
                return None
            except Exception as exc:  # yt-dlp, OSError, SafetyError, ApiError...
                if not spec.use_cookies and not flag.is_set() and self._needs_cookies(exc):
                    spec.use_cookies = True  # un solo reintento
                    report(
                        stage="downloading", progress=None, force=True,
                        message="YouTube pide sesión: reintentando con cookies.",
                    )
                    continue
                return self._end_with_error(item, flag, exc)
        if spec.name and not result.duplicate:
            result.title = spec.name

        # cancel() activa la bandera con este candado: o llega antes de guardar y se
        # respeta, o el elemento ya quedó en done.
        with self._lock:
            if flag.is_set():
                self._cancel_item(item)
                return None
            if result.duplicate:
                self._complete_item(item, status="skipped", track_id=result.track_id)
                return None
            try:
                track_id = self._store_track(job_id, result, spec)
            except Exception as exc:
                return self._fail_item(item, str(exc))
            self._complete_item(item, status="done", progress=1.0, track_id=track_id)
            return None

    def _needs_cookies(self, exc: Exception) -> bool:
        """Fallo de sesión o anti-bots y hay cookies activas para reintentar."""
        if self.cookies is None or not self.cookies.usable:
            return False
        kind = safety.classify_error(getattr(exc, "message", None) or exc)
        return kind in ("login_required", "bot_check")

    def _run_export_item(
        self, job_id: str, item: dict, flag: threading.Event, params: dict, measurements: dict
    ) -> None:
        self.db.update_item(item["id"], status="running")
        item = self.db.get_item(item["id"]) or item
        self._emit_item(item)
        try:
            spec = params["items"][item["position"] - 1]
            track = self.db.get_track(item["track_id"] or "")
            if track is None:
                raise SafetyError("La pista ya no existe.")
            root = self._music_root()  # antes de gastar tiempo codificando
            output = exports.render(
                self.data_dir, self.data_dir / "tmp" / job_id, item["id"], track,
                item["format"], spec, params, self._progress_reporter(job_id, item),
                flag, measurements,
            )
            rel = musicout.publish(root, output, spec["base_name"], item["format"], (), flag)
            # Ya está en la música: nada de aquí en adelante puede marcarlo como error,
            # o el reintento lo duplicaría.
            self._discard_output(output)
            try:
                self.db.add_music_export(track["id"], rel, item["id"])
            except sqlite3.Error:  # p. ej. borraron la pista mientras se exportaba
                logger.warning("no se pudo anotar el origen de una exportación", exc_info=True)
            self._complete_item(item, status="done", progress=1.0, output_name=rel, output_in="musica")
        except media.Cancelled:
            self._cancel_item(item)
        except Exception as exc:  # MediaError, OSError, SafetyError...
            self._end_with_error(item, flag, exc)

    def _run_local_item(
        self, job_id: str, item: dict, flag: threading.Event, params: dict
    ) -> None:
        self.db.update_item(item["id"], status="running")
        item = self.db.get_item(item["id"]) or item
        self._emit_item(item)
        try:
            rel = params["files"][item["position"] - 1]
            if self.library is None:
                raise SafetyError("No hay carpeta de música.")
            root = self._music_root()
            output = local.render(
                self.library.path(rel), self.data_dir / "tmp" / job_id, item["id"],
                item["format"], params["loudness"],
                self._progress_reporter(job_id, item), flag,
            )
            folders, base = local.output_location(rel)
            name = musicout.publish(root, output, base, item["format"], folders, flag)
            self._discard_output(output)
            try:
                self.db.add_local_copy(name, item["id"])
            except sqlite3.Error:
                logger.warning("no se pudo anotar una copia local", exc_info=True)
            self._complete_item(item, status="done", progress=1.0, output_name=name, output_in="musica")
        except media.Cancelled:
            self._cancel_item(item)
        except Exception as exc:  # MediaError, OSError, SafetyError...
            self._end_with_error(item, flag, exc)

    @staticmethod
    def _discard_output(output: Path) -> None:
        with contextlib.suppress(OSError):  # tmp/ se borra entero al acabar el trabajo
            output.unlink()

    def _music_root(self) -> Path:
        """La carpeta de música, comprobada; nunca se guarda en otro sitio si falla."""
        if self.library is None:
            raise musicout.MusicFolderError(f"No hay carpeta de música. {musicout.SETTINGS_HINT}")
        return musicout.check_folder(self.library.root)

    def _recover_originals(self, job_id: str) -> None:
        """Antes del lote: devuelve lo que una caída dejó apartado y avisa del resto."""
        if self.library is None:
            return
        for label, reason in flac.recover(self.library.root):
            self.db.add_skipped_item(job_id, label, shorten(reason))

    def _run_flac_item(
        self, job_id: str, item: dict, flag: threading.Event, params: dict
    ) -> None:
        """Convierte o actualiza en la propia carpeta; lo que no se puede, se omite."""
        self.db.update_item(item["id"], status="running")
        item = self.db.get_item(item["id"]) or item
        self._emit_item(item)
        try:
            if self.converter is None:
                raise SafetyError("No hay carpeta de música.")
            rel = self.converter.process(
                params["files"][item["position"] - 1], self.data_dir / "tmp" / job_id,
                self._progress_reporter(job_id, item), flag, self._lock,
            )
        except media.Cancelled:
            self._cancel_item(item)
        except (flac.Skip, SafetyError, ApiError) as exc:
            self._skip_item(item, str(exc))
        except OSError as exc:  # el mensaje completo lleva rutas
            self._end_with_error(item, flag, SafetyError(f"Error de disco: {exc.strerror}."))
        except Exception:
            logger.exception("no se pudo convertir un archivo")
            self._end_with_error(item, flag, SafetyError("No se pudo convertir; el original no se tocó."))
        else:
            self.db.update_item(item["id"], status="done", progress=1.0)
            self._emit_item(self.db.get_item(item["id"]) or item, new_id=local.file_id(rel))

    def _skip_item(self, item: dict, reason: str) -> None:
        self.db.update_item(item["id"], status="skipped", error=shorten(reason))
        skipped = self.db.get_item(item["id"]) or item
        self._emit_item(skipped, error=skipped.get("error"))

    def _complete_item(self, item: dict, **fields: Any) -> None:
        self.db.update_item(item["id"], **fields)
        self._emit_item(self.db.get_item(item["id"]) or item)

    def _end_with_error(
        self, item: dict, flag: threading.Event, exc: Exception
    ) -> Optional[str]:
        if flag.is_set():
            self._cancel_item(item)
            return None
        return self._fail_item(item, getattr(exc, "message", None) or exc)

    def _fail_item(self, item: dict, error: Any) -> str:
        fields = safety.error_fields(error)
        if isinstance(error, musicout.MusicFolderError):
            fields["error_kind"], fields["error"] = "music_folder", shorten(error)
        if fields["error_kind"] == "login_required" and self.cookies is not None:
            fields["error"] = self.cookies.login_message()
        detail = getattr(error, "detail", None)
        if detail:  # stderr de ffmpeg: la causa real para «Detalles»
            fields["error_detail"] = safety.ffmpeg_detail(detail) or safety.clean_error_text(
                detail, MAX_ERROR
            )
        self.db.update_item(item["id"], status="failed", **fields)
        item = self.db.get_item(item["id"]) or item
        self._emit_item(
            item,
            error=item.get("error"),
            error_kind=item.get("error_kind"),
            error_detail=item.get("error_detail"),
        )
        return fields["error_kind"]

    def _store_track(self, job_id: str, result: DownloadResult, spec: ItemSpec) -> str:
        if result.media is None:
            raise SafetyError("La descarga no devolvió un archivo.")
        media = result.media
        tmp_root = (self.data_dir / "tmp" / job_id).resolve()
        source = Path(media.path).resolve()
        if not source.is_file() or not source.is_relative_to(tmp_root):
            raise SafetyError("El archivo quedó fuera de tmp.")
        track_id = uuid.uuid4().hex
        destination = self.data_dir / "biblioteca" / track_id
        destination.mkdir(parents=True, exist_ok=True)
        file_name = f"original.{media.container}"
        final = destination / file_name
        os.replace(source, final)
        chmod_readonly(final)
        has_cover = 0
        if result.cover is not None and Path(result.cover).is_file():
            try:
                os.replace(result.cover, destination / "cover.jpg")
                chmod_readonly(destination / "cover.jpg")
                has_cover = 1
            except OSError:
                has_cover = 0
        kind = result.kind or spec.mode
        meta = result.source_meta or {}
        track = {
            "id": track_id,
            "source_url": result.source_url or spec.url,
            "extractor": result.extractor or "desconocido",
            "source_id": result.source_id or track_id,
            "kind": kind,
            "file_name": file_name,
            "container": media.container,
            "vcodec": media.vcodec,
            "acodec": media.acodec,
            "height": media.height,
            "duration": media.duration,
            "title": _meta(result.title or spec.title or "sin titulo"),
            "artist": _meta(result.artist) if result.artist else None,
            "album": _meta(result.album) if result.album else None,
            "has_cover": has_cover,
            "created_at": utc_now(),
            "channel": _meta(result.channel) if result.channel else None,
            "channel_url": result.channel_url,
            "description": result.description,
            "tags": json.dumps(result.tags, ensure_ascii=False) if result.tags else None,
            "source_meta": json.dumps(meta, ensure_ascii=False) if meta else None,
            "channel_avatar": (
                self.avatar_of(result.channel_url) if result.channel_url else None
            ),
        }
        try:
            found = genres.youtube_for_track(
                source_meta=meta,
                tags=result.tags,
                title=track["title"],
                artist=track["artist"],
                album=track["album"],
                channel=track["channel"],
            )
        except Exception as exc:
            logger.warning(
                "no se pudieron calcular los géneros (%s) de la pista %s",
                type(exc).__name__,
                track_id,
            )
            found = None
        track["genres"] = (
            json.dumps(list(found.genres), ensure_ascii=False)
            if found is not None and found.genres
            else None
        )
        track["genre_source"] = "auto"
        self.db.create_track(track)
        if found is not None:
            try:
                self.db.set_track_tags(
                    track_id,
                    [
                        {"tag": row.tag, "source": row.source, "weight": row.weight,
                         "is_genre": row.is_genre}
                        for row in found.rows
                    ],
                )
            except Exception as exc:
                logger.warning(
                    "no se pudieron guardar los tags (%s) de la pista %s",
                    type(exc).__name__,
                    track_id,
                )
        return track_id

    def _progress_reporter(self, job_id: str, item: dict) -> Report:
        last = [0.0]

        last_stage = [None]

        def report(
            *,
            stage: Optional[str] = None,
            progress: Optional[float] = None,
            downloaded_bytes: Optional[int] = None,
            total_bytes: Optional[int] = None,
            speed: Optional[float] = None,
            eta: Optional[int] = None,
            message: Optional[str] = None,
            force: bool = False,
        ) -> None:
            now = time.monotonic()
            if not force and stage == last_stage[0] and now - last[0] < 0.25:
                return
            last[0] = now
            last_stage[0] = stage
            payload: dict[str, Any] = {
                "job_id": job_id,
                "item_id": item["id"],
                "position": item["position"],
                "status": "running",
            }
            values = {
                "stage": stage,
                "progress": progress,
                "downloaded_bytes": downloaded_bytes,
                "total_bytes": total_bytes,
                "speed": speed,
                "eta": eta,
                "message": message,
            }
            payload.update({key: value for key, value in values.items() if value is not None})
            payload["progress"] = progress  # null = barra indeterminada
            self.bus.publish("item", payload)

        return report

    def _finish_job(self, job_id: str, flag: threading.Event) -> None:
        items = self.db.list_items(job_id)
        finished = [item for item in items if item["status"] in ("done", "skipped")]
        cancelled = flag.is_set() or any(item["status"] == "cancelled" for item in items)
        if cancelled:
            status = "cancelled"
        elif finished:
            status = "done"
        else:
            status = "failed"
        self.db.update_job(job_id, status=status, finished_at=utc_now())
        self.emit_job(job_id)


def _meta(value: Optional[str]) -> str:
    """Metadatos de yt-dlp: sin control y máximo 300 caracteres, sin fallar."""
    try:
        return sanitize_metadata(str(value or ""))
    except Exception:
        text = " ".join(str(value or "").split())
        return text[:300]

"""Modo escritorio (``MUSICA_ESCRITORIO=1``): elegir carpetas, aplicarlas reiniciando y salir.

El contrato con el supervisor está en ``.opencode/specs/windows-exe/spec.md``. La API nunca recibe rutas: la
carpeta la devuelve el selector del sistema (``MUSICA_ELEGIR``) y la página solo maneja el id de la propuesta.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import actualizar, carpetas, enuso
from .safety import ApiError, not_found
from .version import __version__

if TYPE_CHECKING:  # pragma: no cover
    from .api import AppContext

EXIT_SALIR = 0
EXIT_REINICIAR = 75
POSTS = frozenset(f"/api/desktop/{nombre}" for nombre in ("folders/pick", "folders/apply", "quit", "update"))
AVISOS = ("carpetas_revertidas",)
PICK_TIMEOUT = 600.0  # el selector abierto
PROPOSAL_TTL = 600.0
PICK_POLL = 0.2
INSTANCE = uuid.uuid4().hex  # cambia al reiniciar: así la página sabe que ya es otro proceso

logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Proposal:
    data: str
    music: str
    expires: float


class Desktop:
    def __init__(self, config: Path, chooser: str, notice: Optional[str] = None) -> None:
        self.config = config
        self.chooser = chooser
        self.notice = notice if notice in AVISOS else None
        self.picking = False
        self.proposals: dict[str, Proposal] = {}

    @classmethod
    def from_env(cls) -> Optional["Desktop"]:
        if os.environ.get("MUSICA_ESCRITORIO") != "1":
            return None
        return cls(
            Path(os.environ.get("MUSICA_CONFIG", "")),
            os.environ.get("MUSICA_ELEGIR", ""),
            os.environ.get("MUSICA_AVISO"),
        )


class PickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Literal["data", "music"]


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: str = Field(min_length=1, max_length=64)


class Nothing(BaseModel):
    model_config = ConfigDict(extra="forbid")


async def _choose(chooser: str, initial: str, request: Request) -> Optional[str]:
    """Abre el selector sin bloquear la app. ``None``: cancelado, caducado o la página se fue."""
    with tempfile.TemporaryDirectory(prefix="md-time-elegir-", ignore_cleanup_errors=True) as tmp:
        salida = Path(tmp) / "salida.json"
        # PyInstaller: el selector es otro programa congelado; no debe heredar el entorno de este.
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        try:
            proc = subprocess.Popen(
                [chooser, "--elegir-carpeta", initial, str(salida)], stdin=subprocess.DEVNULL, env=env
            )
        except (OSError, ValueError) as exc:
            logger.error("No pude abrir el selector de carpetas: %s", exc)
            raise ApiError(500, "picker_failed", "No pude abrir el selector de carpetas.") from None
        # Con el cuerpo ya leído, lo siguiente que llega es «http.disconnect». «request.is_disconnected()»
        # no lo ve a través de los middlewares, así que se espera en una tarea aparte.
        gone = asyncio.ensure_future(request.receive())
        try:
            fin = time.monotonic() + PICK_TIMEOUT
            while proc.poll() is None:
                if time.monotonic() >= fin or gone.done():
                    return None
                await asyncio.sleep(PICK_POLL)
        finally:
            gone.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        try:
            path = json.loads(salida.read_text(encoding="utf-8-sig"))["path"]
            if path is not None and (not isinstance(path, str) or "\x00" in path):
                raise ValueError("«path» no es un texto")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.error("El selector de carpetas salió con código %s sin una respuesta válida: %s", proc.returncode, exc)
            raise ApiError(500, "picker_failed", "El selector de carpetas falló. Vuelve a intentarlo.") from None
        return path


def _count_tracks(data: Path) -> Optional[int]:
    """Canciones de una biblioteca que no está abierta aquí; no escribe nada en ella."""
    database = data / carpetas.BASE_DE_DATOS
    try:
        wal = database.with_name(database.name + "-wal")
        # Sin WAL pendiente, «immutable» no crea ni bloquea ningún archivo.
        modo = "mode=ro" if wal.is_file() and wal.stat().st_size else "mode=ro&immutable=1"
        conn = sqlite3.connect(f"{database.absolute().as_uri()}?{modo}", uri=True, timeout=2)
        try:
            return conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error):
        return None


def _evaluate(key: str, picked: str, data: str, music: str) -> tuple[str, str, carpetas.Verdict]:
    """El par que quedaría al usar ``picked`` para ``key``: (datos, música, veredicto)."""
    actual = data if key == "data" else music
    picked = carpetas.ruta_completa(picked) or picked
    if carpetas.misma_carpeta(picked, actual):
        return data, music, carpetas.Verdict(False, "unchanged", "Ya estás usando esa carpeta.")
    if key == "music":
        verdict = carpetas.check_pair(Path(data), Path(picked))
        # La biblioteca no cambia: que exista no dice nada de la carpeta de música.
        return data, picked, carpetas.Verdict(verdict.ok, verdict.code, verdict.message, verdict.warnings)
    verdict = carpetas.check_pair(Path(picked), Path(music))
    if verdict.code == "subfolder":  # con otras cosas dentro se usa una subcarpeta propia
        sub = os.path.join(picked, carpetas.SUBCARPETA)
        if carpetas.misma_carpeta(sub, data):
            return data, music, carpetas.Verdict(False, "unchanged", "Ya estás usando esa carpeta.")
        propuesta = carpetas.check_pair(Path(sub), Path(music))
        if propuesta.ok:
            aviso = f"La carpeta elegida ya tiene otros archivos: se usará su subcarpeta {carpetas.SUBCARPETA}."
            return sub, music, carpetas.Verdict(
                True, "ok", propuesta.message, [aviso, *propuesta.warnings], propuesta.library
            )
        if propuesta.code == "subfolder":
            propuesta = carpetas.Verdict(
                False, "subfolder", f"La subcarpeta {carpetas.SUBCARPETA} ya existe y tiene otros archivos."
            )
        return sub, music, propuesta
    return picked, music, verdict


def _prepare_data(data: Path) -> None:
    """Crea la carpeta de datos y prueba que se puede escribir; si falla, quita lo que creó."""
    creadas: list[Path] = []
    try:
        falta = data
        while not falta.exists() and falta != falta.parent:
            creadas.append(falta)
            falta = falta.parent
        data.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=data):
            pass
    except OSError as exc:
        for carpeta in creadas:  # de dentro afuera y solo si están vacías
            try:
                carpeta.rmdir()
            except OSError:
                pass
        raise ApiError(409, "folders_invalid", f"No puedo escribir en esa carpeta ({exc.strerror or exc}).") from None


def write_config(path: Path, data: str, music: str) -> None:
    """``config.json`` del contrato, en UTF-8 y de una sola vez."""
    contenido = json.dumps({"version": 1, "data_dir": data, "music_dir": music}, ensure_ascii=False, indent=2)
    fd, temporal = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(contenido + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporal, path)
    finally:
        Path(temporal).unlink(missing_ok=True)


def _exit_later(ctx: "AppContext", code: int, body: dict) -> JSONResponse:
    """202 y, ya enviada la respuesta, se pide el cierre ordenado."""
    ctx.restarting = True
    return JSONResponse(body, status_code=202, background=BackgroundTask(ctx.request_exit, code))


def build_router(ctx: "AppContext") -> APIRouter:
    router = APIRouter(prefix="/api/desktop")

    def require() -> Desktop:
        if ctx.desktop is None:
            raise not_found("Solo en la app de Windows.")
        return ctx.desktop

    @router.get("")
    def info() -> dict:
        if ctx.desktop is None:
            return {"desktop": False, "version": __version__}
        return {"desktop": True, "version": __version__, "notice": ctx.desktop.notice, "instance": INSTANCE}

    @router.post("/folders/pick")
    async def pick(payload: PickRequest, request: Request) -> dict:
        desktop = require()
        if desktop.picking:
            raise ApiError(409, "picker_busy", "Ya hay un selector de carpetas abierto.")
        desktop.picking = True
        try:
            data, music = str(ctx.data_dir), str(ctx.local.root)
            picked = await _choose(desktop.chooser, data if payload.key == "data" else music, request)
            if picked is None:
                return {"cancelled": True}
            data, music, verdict = await run_in_threadpool(_evaluate, payload.key, picked, data, music)
            warnings = list(verdict.warnings)
            count = None
            if verdict.ok and verdict.library:
                count = await run_in_threadpool(_count_tracks, Path(data))
                if (Path(data) / enuso.NOMBRE).is_file():
                    warnings.append(
                        "Esa biblioteca puede estar abierta en otro MD-Time (por ejemplo, en Docker). "
                        "Ciérralo antes; si sigue abierto, se volverá a las carpetas de ahora."
                    )
            proposal = uuid.uuid4().hex
            now = time.monotonic()
            desktop.proposals = {k: v for k, v in desktop.proposals.items() if v.expires > now}
            if verdict.ok:
                desktop.proposals[proposal] = Proposal(data, music, now + PROPOSAL_TTL)
            return {
                "proposal": proposal,
                "path": data if payload.key == "data" else music,
                "ok": verdict.ok,
                "message": verdict.message,
                "warnings": warnings,
                "library": verdict.library,
                "count": count,
            }
        finally:
            desktop.picking = False

    @router.post("/folders/apply", status_code=202)
    def apply(payload: ApplyRequest) -> JSONResponse:
        desktop = require()
        with ctx.restart_lock:
            if ctx.restarting:
                raise ApiError(409, "restarting", "MD-Time ya se está reiniciando.")
            proposal = desktop.proposals.get(payload.proposal)
            if proposal is None or proposal.expires <= time.monotonic():
                raise ApiError(404, "proposal_expired", "Esa elección ya no vale. Elige la carpeta otra vez.")
            if ctx.db.active_jobs():
                raise ApiError(
                    409, "jobs_active",
                    "Hay descargas o conversiones en curso. Espera a que terminen o cancélalas en la Cola.",
                )
            del desktop.proposals[payload.proposal]  # sirve una vez
            verdict = carpetas.check_pair(Path(proposal.data), Path(proposal.music))
            if not verdict.ok:
                raise ApiError(409, "folders_invalid", verdict.message)
            _prepare_data(Path(proposal.data))
            try:
                write_config(desktop.config.with_name("config.nueva.json"), proposal.data, proposal.music)
            except OSError as exc:
                logger.error("No pude escribir la configuración nueva: %s", exc)
                raise ApiError(500, "config_not_saved", "No pude guardar las carpetas nuevas.") from None
            return _exit_later(ctx, EXIT_REINICIAR, {"restarting": True})

    @router.post("/update")
    async def update(payload: Nothing) -> dict:
        require()
        return await actualizar.buscar(__version__)

    @router.post("/quit", status_code=202)
    def quit_app(payload: Nothing) -> JSONResponse:
        require()
        return _exit_later(ctx, EXIT_SALIR, {"quitting": True})

    return router

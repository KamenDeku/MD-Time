"""Instancia única, órdenes entre instancias, grupos de procesos y carpetas del sistema."""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
from pathlib import Path
from typing import Optional

ES_WINDOWS = os.name == "nt"
if ES_WINDOWS:
    from . import windows

ORDENES = ("mostrar", "salir")


def carpeta_app() -> Path:
    """``%LOCALAPPDATA%\\MD-Time-App`` (no ``MD-Time``: es de los iconos de la versión Docker)."""
    local = os.environ.get("LOCALAPPDATA", "").strip()
    return (Path(local) if local else Path.home() / "AppData" / "Local") / "MD-Time-App"


def carpeta_musica() -> Path:
    conocida = windows.carpeta_musica() if ES_WINDOWS else None
    return conocida or Path.home() / "Music"


class Instancia:
    """Bloqueo de instancia única para una carpeta de la app. Lanza BlockingIOError si ya hay otra."""

    def __init__(self, base: Path) -> None:
        base.mkdir(parents=True, exist_ok=True)
        if ES_WINDOWS:
            marca = hashlib.sha256(str(base).lower().encode("utf-8")).hexdigest()[:16]
            self._mutex = windows.Mutex(f"Local\\MD-Time-App-{marca}")
        else:
            import fcntl

            self._archivo = open(base / "instancia.lock", "a")
            try:
                fcntl.flock(self._archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self._archivo.close()
                raise BlockingIOError(str(base)) from None

    def soltar(self) -> None:
        if ES_WINDOWS:
            self._mutex.cerrar()
        else:
            self._archivo.close()


def hay_instancia(base: Path) -> bool:
    try:
        Instancia(base).soltar()
    except BlockingIOError:
        return True
    return False


def dar_orden(base: Path, orden: str) -> None:
    if orden == "mostrar" and ES_WINDOWS:
        windows.ceder_primer_plano()
    base.mkdir(parents=True, exist_ok=True)
    (base / f"orden-{orden}").touch()


def hay_orden(base: Path, orden: str) -> bool:
    return (base / f"orden-{orden}").exists()


def tomar_orden(base: Path, orden: str) -> bool:
    try:
        (base / f"orden-{orden}").unlink()
    except OSError:
        return False
    return True


class Grupo:
    """Un proceso hijo y todo lo que él lance: ``cerrar()`` no deja ninguno vivo.

    En Windows es un Job Object (mueren también si el supervisor cae); en Linux, una sesión propia."""

    def __init__(self, comando: list[str], **opciones) -> None:
        opciones.setdefault("stdin", subprocess.DEVNULL)
        if ES_WINDOWS:
            self.proceso = subprocess.Popen(comando, **opciones)
            self._job: Optional[object] = windows.Job(self.proceso)
        else:
            self.proceso = subprocess.Popen(comando, start_new_session=True, **opciones)
            self._job = None

    def vivo(self) -> bool:
        if self._job is not None and self._job.activos():
            return True
        return self.proceso.poll() is None

    def pids(self) -> set[int]:
        return self._job.pids() if self._job is not None else set()

    def cerrar(self) -> None:
        if ES_WINDOWS:
            if self._job is not None:
                self._job.cerrar()
        else:
            try:
                os.killpg(self.proceso.pid, signal.SIGKILL)
            except OSError:
                pass
        if self.proceso.poll() is None:
            self.proceso.kill()
        try:
            self.proceso.wait(10)
        except subprocess.TimeoutExpired:
            pass

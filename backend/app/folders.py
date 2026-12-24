"""Comprobación de las carpetas de datos y de música (Ajustes → «Tus carpetas»).

Solo informa: las carpetas las conecta Docker (o ``.env``) antes de arrancar; en la app de Windows se
cambian con ``desktop``. La petición no lleva rutas. Las rutas que se muestran vienen de variables informativas
(``MUSICA_DIR_ANFITRION`` y ``MUSICA_LOCAL_ANFITRION``) y son solo texto: nunca se abren.

* Datos: se crea y borra un archivo temporal para saber si se puede escribir; se borra siempre.
* Música: no se escribe nada; solo se consulta el permiso y se recorre con el mismo recorrido de
  «Archivos», en una copia aparte para no tocar la lista que ya tiene la app.
"""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from . import local

HOST_DATA_VAR = "MUSICA_DIR_ANFITRION"
HOST_MUSIC_VAR = "MUSICA_LOCAL_ANFITRION"

# Una comprobación a la vez. Quien llega con otra en marcha no espera (esperar acumularía hilos del
# servidor): recibe ``FoldersBusy`` y la API responde 409.
_LOCK = threading.Lock()


class FoldersBusy(Exception):
    """Ya hay una comprobación en marcha."""


def _host_path(name: str) -> Optional[str]:
    value = os.environ.get(name, "").strip()
    return value or None


def _can(path: Path, mode: int) -> bool:
    try:
        return os.access(path, mode)
    except OSError:
        return False


def _data_folder(root: Path, count_tracks: Callable[[], int]) -> dict:
    exists = root.is_dir()
    readable = exists and _can(root, os.R_OK | os.X_OK)
    writable = False
    if exists:
        handle = None
        name: Optional[str] = None
        try:
            fd, name = tempfile.mkstemp(prefix=".comprobar-", dir=root)
            handle = fd
            os.write(fd, b"x")
            writable = True
        except OSError:
            writable = False
        finally:
            if handle is not None:
                try:
                    os.close(handle)
                except OSError:
                    pass
            if name is not None:
                try:
                    os.unlink(name)
                except FileNotFoundError:
                    pass
                except OSError:
                    writable = False  # no se pudo dejar como estaba: no se da por bueno
    count: Optional[int] = None
    if readable:
        try:
            count = count_tracks()
        except Exception:  # base de datos ilegible: la pantalla dice «no se pudo contar»
            count = None
    return {"exists": exists, "readable": readable, "writable": writable, "count": count,
            "truncated": False}


def _music_folder(root: Path) -> dict:
    exists = root.is_dir()
    readable = exists and _can(root, os.R_OK | os.X_OK)
    writable = exists and _can(root, os.W_OK | os.X_OK)  # solo se consulta; no se escribe
    count: Optional[int] = None
    truncated = False
    if readable:
        try:
            listing = local.LocalLibrary(root).scan()
            count, truncated = len(listing["files"]), bool(listing["truncated"])
        except OSError:
            count = None
    return {"exists": exists, "readable": readable, "writable": writable, "count": count,
            "truncated": truncated}


def check(data_dir: Path, music_dir: Path, count_tracks: Callable[[], int], *, desktop: bool = False) -> dict:
    # En la app de Windows las rutas son las reales, aunque el equipo tenga las variables de Docker.
    host_data = None if desktop else _host_path(HOST_DATA_VAR)
    host_music = None if desktop else _host_path(HOST_MUSIC_VAR)
    docker = host_data is not None
    if not _LOCK.acquire(blocking=False):
        raise FoldersBusy()
    try:
        data = _data_folder(Path(data_dir), count_tracks)
        music = _music_folder(Path(music_dir))
    finally:
        _LOCK.release()
    # Fuera de Docker la ruta real es la del equipo; en Docker, solo la que dice la variable
    # (la de dentro del contenedor, /data, no le sirve a nadie).
    data["path"] = host_data if docker else str(data_dir)
    music["path"] = host_music if docker else str(music_dir)
    return {"docker": docker, "folders": [{"key": "data", **data}, {"key": "music", **music}]}

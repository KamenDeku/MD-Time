"""Lista de «Archivos»: la música propia y las descargas de la Biblioteca, juntas y sin repetidos.

Una descarga que ya tiene una versión exportada en la carpeta de música (y esa versión sigue
existiendo) lleva ``exported: True``: la interfaz la oculta en la vista normal (sale solo la exportada)
y la muestra con «Solo originales». La original sigue en la Biblioteca.

Cada archivo lleva ``copy``: ``True`` si es una copia que hizo MD-Time (exportación de una descarga
o copia de igualar el volumen); ``False`` si es un original. «Solo originales» se filtra en la interfaz.
"""

from __future__ import annotations

import threading
from pathlib import Path, PurePosixPath
from typing import Callable

from . import exports, local, safety
from .db import Database


def kind_of_ext(ext: str) -> str:
    return "video" if ext in safety.VIDEO_EXTS else "audio"


class Coalescer:
    """Peticiones a la vez comparten un recorrido, sin datos viejos.

    Cada una recibe el primer recorrido que empieza después de que llegó: como mucho hay uno en
    curso y otro esperando. No se guarda nada para las siguientes.
    """

    def __init__(self, work: Callable[[], dict]) -> None:
        self._work = work
        self._changed = threading.Condition()
        self._started = self._finished = 0
        self._running = False
        self._outcome: tuple = (None, None)  # (resultado, error) del último terminado

    def __call__(self) -> dict:
        with self._changed:
            wanted = self._started + 1
            while self._finished < wanted and self._running:
                self._changed.wait()
            if self._finished >= wanted:
                return self._result(self._outcome)
            self._running = True
            self._started += 1
        outcome: tuple = (None, RuntimeError("No se pudo leer la carpeta."))
        try:
            outcome = (self._work(), None)
        except Exception as exc:
            outcome = (None, exc)
        finally:
            with self._changed:
                self._outcome = outcome
                self._finished = self._started
                self._running = False
                self._changed.notify_all()
        return self._result(outcome)

    @staticmethod
    def _result(outcome: tuple) -> dict:
        value, error = outcome
        if error is not None:
            raise error
        return value


def listing(db: Database, library: local.LocalLibrary, data_dir: Path) -> dict:
    scan = library.scan()  # nunca mira biblioteca/, exportados/ ni tmp/ de la carpeta de datos
    copies = db.copy_rels()
    present: set[str] = set()
    files: list[dict] = []
    for entry in scan["files"]:
        rel = PurePosixPath(entry["folder"], entry["name"]).as_posix() if entry["folder"] else entry["name"]
        present.add(rel)
        files.append({**entry, "source": "local", "kind": kind_of_ext(entry["ext"]),
                      "copy": rel in copies})

    exported = db.exported_rels()
    library_dir = Path(data_dir) / "biblioteca"
    tracks = db.list_tracks()
    infos = local.stat_all([library_dir / t["id"] / t["file_name"] for t in tracks])
    for track, info in zip(tracks, infos):
        if info is None:  # el archivo ya no está: no hay nada que medir ni exportar
            continue
        ext = Path(track["file_name"]).suffix.lower().lstrip(".")
        base = exports.default_base_name(None, {"artist": track["artist"], "title": track["title"]})
        files.append({
            "id": track["id"], "name": f"{base}.{ext}", "folder": "", "ext": ext,
            "size": info.st_size, "source": "download", "kind": track["kind"],
            "channel": track["channel"], "copy": False,
            "exported": bool(exported.get(track["id"], set()) & present),
        })
    return {
        "folder": scan["folder"], "exists": scan["exists"], "truncated": scan["truncated"],
        "files": files,
    }

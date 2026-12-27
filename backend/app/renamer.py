"""Corrige nombres en la carpeta de música local: analizar, aplicar y deshacer.

El cliente solo manda ids. Cada renombrado se anota en SQLite antes de hacerse,
nunca pisa otro archivo (tampoco uno que solo difiera en mayúsculas) y se puede
deshacer aunque el lote se corte a medias.
"""

from __future__ import annotations

import os
import threading
import unicodedata
import uuid
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from . import identify, naming, safety
from .db import Database, utc_now
from .local import LocalLibrary, file_id

MAX_NAME_BYTES = 250  # NAME_MAX son 255 en Linux y 255 caracteres en Windows


class Skip(Exception):
    """El archivo no se toca; el mensaje se muestra al usuario."""


def _same(name: str) -> str:
    """Dos nombres con la misma clave chocan en Windows."""
    return unicodedata.normalize("NFC", name).casefold()


def check_name(name: str, ext: str) -> str:
    """Nombre sin extensión, válido en Windows. No recorta: si no cabe, se omite."""
    safe = safety.sanitize_file_name(name, max_chars=MAX_NAME_BYTES, max_bytes=10_000)
    safe = safe.lstrip(". ")
    if not safe or safe == "sin titulo" and name.strip() != safe:
        raise Skip("El nombre no es válido.")
    if len((safe + ext).encode("utf-8")) > MAX_NAME_BYTES:
        raise Skip("El nombre es demasiado largo.")
    return safe


def _move(source: Path, target: Path) -> None:
    """Renombra sin sobrescribir."""
    if os.name != "nt":  # en Windows os.rename ya falla si el destino existe
        try:
            os.link(source, target, follow_symlinks=False)  # un enlace se mueve como enlace
        except FileExistsError:
            raise Skip("Ya existe un archivo con ese nombre.") from None
        except OSError:  # el sistema de archivos no admite enlaces duros
            if os.path.lexists(target):
                raise Skip("Ya existe un archivo con ese nombre.") from None
        else:
            os.unlink(source)
            return
    try:
        os.rename(source, target)
    except FileExistsError:  # Windows: el destino existe; otros errores siguen como OSError
        raise Skip("Ya existe un archivo con ese nombre.") from None


def _rename(source: Path, target: Path, temp: Path) -> None:
    names = os.listdir(source.parent)
    if any(n != source.name and _same(n) == _same(target.name) for n in names):
        raise Skip("Ya existe un archivo con ese nombre.")
    if _same(source.name) != _same(target.name):
        _move(source, target)
        return
    # Solo cambian las mayúsculas: en NTFS hace falta pasar por otro nombre.
    os.rename(source, temp)
    try:
        _move(temp, target)
    except (OSError, Skip):
        os.rename(temp, source)
        raise


class Renamer:
    def __init__(self, db: Database, library: LocalLibrary, data_dir: Path) -> None:
        self._db = db
        self.library = library
        self.data_dir = Path(data_dir)
        self._seen: dict[str, tuple[str, int, int]] = {}  # id -> (ruta, tamaño, mtime)
        self._asked: set[str] = set()  # ids que el usuario mandó identificar
        self.lock = threading.Lock()

    def known_stems(self, idents: list[str]) -> list[tuple[str, str]]:
        """``(id, nombre sin extensión)`` de los archivos ya analizados. Solo lectura."""
        seen = self._seen
        return [(i, identify.stem_of(seen[i][0])) for i in dict.fromkeys(idents) if i in seen]

    def stems(self, idents: list[str]) -> list[str]:
        """Nombres sin extensión de archivos ya analizados; se recuerdan como pedidos."""
        seen = self._seen
        found = [i for i in dict.fromkeys(idents) if i in seen]
        self._asked.update(found)
        return [identify.stem_of(seen[i][0]) for i in found]

    # -- analizar ---------------------------------------------------------------
    def analyze(self, report: Optional[Callable[[int, int], None]] = None) -> dict:
        """Solo lectura."""
        with self.lock:
            scan = self.library.scan()
            rules, warning = naming.load_rules(self.data_dir)
            engine = naming.Engine(rules, (PurePosixPath(f["name"]).stem for f in scan["files"]))
            seen: dict[str, tuple[str, int, int]] = {}
            files = []
            total = len(scan["files"])
            if report is not None:
                report(0, total)
            for done, entry in enumerate(scan["files"], start=1):
                rel = f"{entry['folder']}/{entry['name']}".lstrip("/")
                try:
                    stat = self.library.path(rel).stat()
                except (OSError, safety.SafetyError):
                    if report is not None:
                        report(done, total)
                    continue
                seen[entry["id"]] = (rel, stat.st_size, stat.st_mtime_ns)
                stem = PurePosixPath(entry["name"]).stem
                proposal = engine.propose(naming.Signals(title=stem))
                proposal, link, searched = identify.overlay(
                    engine, self._db, stem, proposal, entry["id"] in self._asked
                )
                files.append({
                    "id": entry["id"], "folder": entry["folder"], "name": stem,
                    "ext": PurePosixPath(entry["name"]).suffix[1:],
                    "proposed": proposal.name, "origin": proposal.origin,
                    "status": proposal.status, "changes": proposal.changes,
                    "reason": proposal.reason, "link": link, "searched": searched,
                })
                if report is not None:
                    report(done, total)
            self._seen = seen
            self._mark_conflicts(files)
            return {
                "folder": scan["folder"], "exists": scan["exists"],
                "truncated": scan["truncated"], "warning": warning, "files": files,
                "undo": self.last_batch(),
            }

    @staticmethod
    def _mark_conflicts(files: list[dict]) -> None:
        def key(entry: dict, name: str) -> tuple[str, str]:
            return entry["folder"], _same(f"{name}.{entry['ext']}")

        current: dict[tuple[str, str], set[str]] = {}  # en Linux puede haber varios por clave
        for f in files:
            current.setdefault(key(f, f["name"]), set()).add(f["id"])
        wanted: dict[tuple[str, str], int] = {}
        for f in files:
            if f["changes"]:
                wanted[key(f, f["proposed"])] = wanted.get(key(f, f["proposed"]), 0) + 1
        for f in files:
            target = key(f, f["proposed"])
            f["conflict"] = f["changes"] and bool(
                current.get(target, set()) - {f["id"]} or wanted[target] > 1
            )

    # -- aplicar ----------------------------------------------------------------
    def apply(
        self,
        choices: list[tuple[str, str]],
        report: Optional[Callable[[int, int], None]] = None,
    ) -> dict:
        with self.lock:
            batch = uuid.uuid4().hex
            root = str(self.library.root.resolve())
            results = []
            total = len(choices)
            if report is not None:
                report(0, total)
            for done, (ident, name) in enumerate(choices, start=1):
                try:
                    results.append(self._apply_one(batch, root, ident, name))
                except (Skip, safety.SafetyError) as exc:
                    results.append(_skipped(ident, str(exc)))
                except OSError as exc:
                    results.append(_skipped(ident, f"No se pudo renombrar: {exc.strerror}."))
                finally:
                    if report is not None:
                        report(done, total)
            done = any(r["status"] == "renamed" for r in results)
            return {"batch": batch if done else None, "results": results}

    def _apply_one(self, batch: str, root: str, ident: str, name: str) -> dict:
        if ident not in self._seen:
            raise Skip("Analiza la carpeta de nuevo.")
        rel, size, mtime = self._seen[ident]
        source = self.library.path(rel)
        stat = source.stat()
        if (stat.st_size, stat.st_mtime_ns) != (size, mtime) or source.name not in os.listdir(source.parent):
            raise Skip("El archivo cambió desde el análisis.")
        target = source.with_name(check_name(name, source.suffix) + source.suffix)
        if target.name == source.name:
            raise Skip("Ya tiene ese nombre.")
        new_rel = PurePosixPath(rel).with_name(target.name).as_posix()
        temp = source.with_name(f".musica-{uuid.uuid4().hex}{source.suffix}")
        row = self._db.add_rename(
            batch=batch, root=root, old_rel=rel, new_rel=new_rel, temp_name=temp.name,
            size=size, mtime_ns=mtime, created_at=utc_now(),
        )
        try:
            _rename(source, target, temp)
        except (OSError, Skip):
            # Si quedó a medias se conserva como pendiente para poder deshacerlo.
            linked = os.path.lexists(target) and os.path.samefile(source, target) if source.exists() else False
            if source.name in os.listdir(source.parent) and not os.path.lexists(temp) and not linked:
                self._db.set_rename_status(row, "fallido")
            raise
        self._db.set_rename_status(row, "hecho")
        self._db.move_music_export(rel, new_rel)  # el rastro de una exportación sigue al archivo
        del self._seen[ident]
        return {"id": ident, "status": "renamed", "name": target.name,
                "new_id": file_id(new_rel), "reason": None}

    # -- deshacer ---------------------------------------------------------------
    def last_batch(self) -> Optional[dict]:
        rows = self._db.last_rename_batch()
        if not rows:
            return None
        return {"batch": rows[0]["batch"], "count": len(rows), "created_at": rows[0]["created_at"]}

    def undo(self, report: Optional[Callable[[int, int], None]] = None) -> dict:
        with self.lock:
            rows = self._db.last_rename_batch()
            results = []
            total = len(rows)
            if report is not None:
                report(0, total)
            for done, row in enumerate(rows, start=1):  # del último al primero
                ident = file_id(row["new_rel"])
                try:
                    status = self._undo_one(row)
                except (Skip, safety.SafetyError) as exc:
                    results.append(_skipped(ident, str(exc)))
                except OSError as exc:
                    results.append(_skipped(ident, f"No se pudo renombrar: {exc.strerror}."))
                else:
                    self._db.set_rename_status(row["id"], status)
                    if status == "deshecho":
                        self._db.move_music_export(row["new_rel"], row["old_rel"])
                    old = PurePosixPath(row["old_rel"]).name
                    if status == "deshecho":
                        results.append({"id": ident, "status": "renamed", "name": old,
                                        "new_id": file_id(row["old_rel"]), "reason": None})
                    else:
                        results.append(_skipped(ident, f"{old}: el archivo ya no está o cambió."))
                finally:
                    if report is not None:
                        report(done, total)
            return {"batch": rows[0]["batch"] if rows else None, "results": results}

    def _undo_one(self, row: dict) -> str:
        """``deshecho`` u ``omitido`` (ya no se puede); ``Skip`` deja reintentar."""
        if row["root"] != str(self.library.root.resolve()):
            raise Skip("La carpeta de música cambió desde que se renombró.")
        folder = self.library.root.resolve().joinpath(*PurePosixPath(row["old_rel"]).parts[:-1])
        old = folder / PurePosixPath(row["old_rel"]).name
        new = folder / PurePosixPath(row["new_rel"]).name
        temp = folder / row["temp_name"]
        if folder.resolve() != folder:
            raise Skip("La carpeta ahora es un enlace.")
        names = set(os.listdir(folder))

        def ours(path: Path) -> bool:
            if path.name not in names or path.is_symlink() or not path.is_file():
                return False
            stat = path.stat()
            return (stat.st_size, stat.st_mtime_ns) == (row["size"], row["mtime_ns"])

        if ours(temp):
            current = temp
        elif ours(new):
            if old.name in names and old.name != new.name and os.path.samefile(old, new):
                os.unlink(new)  # se cortó entre crear el nombre nuevo y quitar el viejo
                return "deshecho"
            current = new
        else:
            return "deshecho" if ours(old) else "omitido"
        # El paso intermedio usa el nombre anotado: si se corta, se puede volver a deshacer.
        _rename(current, old, temp)
        return "deshecho"


def _skipped(ident: str, reason: str) -> dict:
    return {"id": ident, "status": "skipped", "name": None, "new_id": None, "reason": reason}

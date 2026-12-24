"""Entrega de lo exportado a la carpeta de música, sin pisar nada y sin dejar archivos a medias.

``/data`` (la app) y ``/musica`` pueden ser montajes distintos (Docker, Windows): por eso no se
renombra desde ``tmp``. Se copia a un temporal oculto *dentro de la carpeta final* y se publica con
una operación atómica que falla si el nombre ya existe:

1. ``os.link`` (enlace duro): falla con ``FileExistsError`` si el nombre existe.
2. ``renameat2(RENAME_NOREPLACE)`` en Linux, si el sistema no admite enlaces duros.
3. ``os.rename`` en Windows (ya falla si el destino existe).
4. Último recurso: reservar el nombre con ``O_EXCL`` y reemplazar la reserva. Nunca pisa un archivo
   ajeno. Antes de reservar se escribe un marcador (``.mdtime-<32 hex>.res``) con el nombre final:
   si el equipo se apaga entre los dos pasos, al arrancar se borra la reserva vacía.

Los temporales y marcadores propios empiezan por punto, así que la lista de música no los ve, y
``clean_stale`` los borra al arrancar. Un marcador solo puede borrar, además de a sí mismo, un
archivo normal y vacío de su misma carpeta.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import shutil
import stat
import threading
import uuid
from pathlib import Path
from typing import Optional, Sequence

from . import media, safety

TEMP_RE = re.compile(r"^\.mdtime-[0-9a-f]{32}\.exp$")
MARKER_RE = re.compile(r"^\.mdtime-[0-9a-f]{32}\.res$")
MARKER_MAX = 1024  # bytes: de sobra para cualquier nombre de archivo
CHUNK = 1024 * 1024
FREE_MARGIN = 16 * 1024**2  # espacio que debe sobrar tras la copia
MAX_NAMES = 10_000  # " (2)", " (3)"... antes de rendirse
MAX_WALK = 50_000  # entradas que mira la limpieza al arrancar
MAX_DEPTH = 16
SETTINGS_HINT = "Revisa la carpeta de música en Ajustes → Tus carpetas."


class MusicFolderError(safety.SafetyError):
    """La carpeta de música no existe o no se puede escribir (la Cola manda a Ajustes)."""


class NoSpaceError(safety.SafetyError):
    """El disco de la música no tiene espacio libre."""


def _is_reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def check_folder(root: Path) -> Path:
    """La carpeta existe, es una carpeta y se puede escribir en ella; si no, ``MusicFolderError``."""
    try:
        resolved = Path(root).expanduser().resolve()
        if not resolved.is_dir():
            raise MusicFolderError(f"No existe la carpeta de música. {SETTINGS_HINT}")
        probe = resolved / f".mdtime-{uuid.uuid4().hex}.exp"
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        os.unlink(probe)
    except MusicFolderError:
        raise
    except OSError:
        raise MusicFolderError(f"No se puede escribir en la carpeta de música. {SETTINGS_HINT}") from None
    return resolved


def _real_subfolder(base: Path, part: str, create: bool) -> Path:
    """``base/part`` como carpeta real: ni enlace simbólico ni punto de reanálisis; se crea si falta."""
    if part in ("", ".", "..") or "/" in part or "\\" in part or "\x00" in part:
        raise safety.SafetyError("La subcarpeta no es válida.")
    path = base / part
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if not create:
            raise safety.SafetyError("La subcarpeta ya no existe.") from None
        os.mkdir(path)
        info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or _is_reparse(info) or not stat.S_ISDIR(info.st_mode):
        raise safety.SafetyError("La subcarpeta de la música ahora es un enlace; no se escribió nada.")
    return path


def destination(root: Path, folders: Sequence[str], create: bool = True) -> Path:
    """Carpeta final dentro de ``root`` sin seguir enlaces en ningún tramo."""
    folder = check_folder(root)
    for part in folders:
        folder = _real_subfolder(folder, part, create)
    if folder.resolve() != folder:
        raise safety.SafetyError("La subcarpeta de la música ahora es un enlace; no se escribió nada.")
    return folder


def _renameat2_noreplace(src: str, dst: str) -> bool:
    """``renameat2`` con ``RENAME_NOREPLACE`` (Linux). ``False`` si el sistema no lo admite."""
    if not hasattr(os, "uname") or os.name != "posix" or os.uname().sysname != "Linux":
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        function = libc.renameat2
    except (OSError, AttributeError):
        return False
    at_fdcwd = -100
    result = function(at_fdcwd, os.fsencode(src), at_fdcwd, os.fsencode(dst), 1)  # 1 = NOREPLACE
    if result == 0:
        return True
    code = ctypes.get_errno()
    if code == errno.EEXIST:
        raise FileExistsError(code, os.strerror(code), dst)
    if code in (errno.EINVAL, errno.ENOSYS, errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP):
        return False
    raise OSError(code, os.strerror(code))


def _publish_no_replace(temp: Path, final: Path) -> None:
    """Pone ``temp`` en ``final`` sin pisar; ``FileExistsError`` si el nombre ya existe."""
    try:
        os.link(temp, final, follow_symlinks=False)
    except FileExistsError:
        raise
    except (OSError, NotImplementedError):
        pass  # sin enlaces duros (montajes de Windows, FAT...)
    else:
        os.unlink(temp)
        return
    if os.name == "nt":
        os.rename(temp, final)  # en Windows falla si el destino existe
        return
    if _renameat2_noreplace(str(temp), str(final)):
        return
    _publish_reserving(temp, final)


def _sync_folder(folder: Path) -> None:
    """Asegura en disco la entrada recién creada; no todos los sistemas lo permiten."""
    try:
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _write_marker(marker: Path, name: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(marker, flags, 0o600), "wb") as writer:
        writer.write(os.fsencode(name))
        writer.flush()
        os.fsync(writer.fileno())
    _sync_folder(marker.parent)


def _publish_reserving(temp: Path, final: Path) -> None:
    """Último recurso: la reserva con ``O_EXCL`` impide pisar nada; el marcador la hace recuperable."""
    marker = final.parent / f".mdtime-{uuid.uuid4().hex}.res"
    try:
        _write_marker(marker, final.name)
    except BaseException as exc:
        _discard(marker)
        if isinstance(exc, OSError) and exc.errno not in (errno.ENOSPC, errno.EDQUOT):
            raise safety.SafetyError("No se pudo copiar a la carpeta de música: error de disco.") from None
        raise
    try:
        fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    except BaseException:
        # El nombre puede ser de otro: antes de seguir, el marcador se quita o, si no se deja, se vacía.
        try:
            os.unlink(marker)
        except OSError:
            os.truncate(marker, 0)
        raise
    try:
        os.close(fd)
        os.replace(temp, final)
    except BaseException:
        try:
            os.unlink(final)  # la reserva era nuestra y está vacía
        except OSError:
            pass  # el marcador se queda para limpiarla al arrancar
        else:
            _discard(marker)
        raise
    _discard(marker)


class _Reader:
    """Lee por bloques y corta en cuanto se cancela."""

    def __init__(self, handle, cancel: Optional[threading.Event]) -> None:
        self._handle, self._cancel = handle, cancel

    def read(self, size: int = -1) -> bytes:
        if self._cancel is not None and self._cancel.is_set():
            raise media.Cancelled()
        return self._handle.read(size)


def _copy_to_temp(source: Path, temp: Path, cancel: Optional[threading.Event]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with open(source, "rb") as reader, os.fdopen(os.open(temp, flags, 0o600), "wb") as writer:
        shutil.copyfileobj(_Reader(reader, cancel), writer, CHUNK)
        writer.flush()
        os.fsync(writer.fileno())


def stage(source: Path, folder: Path, cancel: Optional[threading.Event] = None) -> Path:
    """Copia ``source`` a un temporal oculto y propio dentro de ``folder``."""
    try:  # aviso temprano y claro; si no se puede medir, la copia misma dirá si falta espacio
        if shutil.disk_usage(folder).free < os.stat(source).st_size + FREE_MARGIN:
            raise NoSpaceError("No hay espacio libre en la carpeta de música.")
    except OSError:
        pass
    temp = folder / f".mdtime-{uuid.uuid4().hex}.exp"
    try:
        _copy_to_temp(source, temp, cancel)
    except BaseException as exc:
        _discard(temp)
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise NoSpaceError("No hay espacio libre en la carpeta de música.") from None
        if isinstance(exc, OSError):
            raise safety.SafetyError("No se pudo copiar a la carpeta de música: error de disco.") from None
        raise
    return temp


def _discard(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def place(temp: Path, folder: Path, base: str, ext: str) -> str:
    """Publica el temporal con el primer nombre libre; devuelve solo el nombre final."""
    name, number = f"{base}.{ext}", 1
    while True:
        try:
            if os.path.lexists(folder / name):
                raise FileExistsError(name)
            _publish_no_replace(temp, folder / name)
            return name
        except FileExistsError:
            number += 1
            if number > MAX_NAMES:
                raise safety.SafetyError("Hay demasiados archivos con ese nombre.") from None
            name = f"{base} ({number}).{ext}"
        except OSError as exc:
            if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                raise NoSpaceError("No hay espacio libre en la carpeta de música.") from None
            raise


def publish(
    root: Path,
    source: Path,
    base: str,
    ext: str,
    folders: Sequence[str] = (),
    cancel: Optional[threading.Event] = None,
) -> str:
    """Copia ``source`` a la carpeta de música y devuelve la ruta relativa final (con ``/``).

    Nunca reemplaza un archivo: si el nombre existe, agrega `` (2)``, `` (3)``... Si algo falla o se
    cancela, no queda nada con el nombre final ni el temporal.
    """
    base = safety.sanitize_file_name(base.lstrip(". "))  # con punto inicial quedaría oculto
    folder = destination(root, folders)
    temp = stage(source, folder, cancel)
    try:
        if cancel is not None and cancel.is_set():
            raise media.Cancelled()
        name = place(temp, folder, base, ext)
    except BaseException:
        _discard(temp)
        raise
    _discard(temp)  # tras el enlace duro el temporal sigue ahí; se quita (ya no existe si se movió)
    try:
        os.chmod(folder / name, 0o644)
    except OSError:
        pass
    return "/".join([*folders, name])


def _reserved_name(marker: Path) -> Optional[str]:
    """El nombre que guarda un marcador, o ``None`` si no es un nombre visible y sin ruta."""
    with open(marker, "rb") as reader:
        data = reader.read(MARKER_MAX + 1)
    if len(data) > MARKER_MAX:
        return None
    try:
        name = os.fsdecode(data)
    except UnicodeDecodeError:
        return None
    if not name or name.startswith(".") or name != name.rstrip(". "):  # incluye "." y ".."
        return None
    if "/" in name or "\\" in name or "\x00" in name or (os.name == "nt" and ":" in name):
        return None
    return name


def _recover_reservation(marker: Path) -> int:
    """Borra la reserva vacía que señala ``marker`` y después el marcador; devuelve cuántos borró."""
    removed = 0
    name = _reserved_name(marker)
    if name is not None:
        target = marker.parent / name
        try:
            info = os.lstat(target)
        except FileNotFoundError:
            pass
        except OSError as exc:
            if exc.errno not in (errno.ENAMETOOLONG, errno.EINVAL):
                raise  # fallo pasajero: el marcador se queda para otro arranque
        else:
            if stat.S_ISREG(info.st_mode) and not _is_reparse(info) and info.st_size == 0:
                os.unlink(target)
                removed += 1
    os.unlink(marker)
    return removed + 1


def clean_stale(root: Path) -> int:
    """Borra lo propio que dejó una caída (temporales, marcadores y sus reservas vacías).

    No sigue enlaces ni mira sin límite.
    """
    removed = seen = 0
    try:
        base = Path(root).expanduser().resolve()
    except (OSError, RuntimeError):
        return 0
    if not base.is_dir():
        return 0
    pending = [(base, 0)]
    while pending:
        folder, depth = pending.pop()
        try:
            with os.scandir(folder) as entries:
                listing = list(entries)
        except OSError:
            continue
        for entry in listing:
            seen += 1
            if seen > MAX_WALK:
                return removed
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH and Path(entry.path).resolve() == Path(entry.path):
                        pending.append((Path(entry.path), depth + 1))
                elif TEMP_RE.match(entry.name) and entry.is_file(follow_symlinks=False):
                    os.unlink(entry.path)
                    removed += 1
                elif MARKER_RE.match(entry.name) and entry.is_file(follow_symlinks=False):
                    removed += _recover_reservation(Path(entry.path))
            except OSError:
                continue
    return removed

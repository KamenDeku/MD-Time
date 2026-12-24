"""Música que ya está en el equipo (contrato §12).

La carpeta la fija el servidor (``MUSICA_LOCAL``); la API solo recibe ids. Los originales
nunca se reescriben: al igualar el volumen se agrega una copia junto al original (``musicout``).
Solo el renombrado (``renamer``) y la conversión a FLAC (``flac``) cambian archivos existentes.
"""

from __future__ import annotations

import hashlib
import math
import os
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from . import media, safety

MAX_FILES = 10_000
MAX_ENTRIES = 50_000  # archivos y carpetas mirados en un recorrido
MAX_DEPTH = 16
# En un disco montado (Windows) cada ``stat`` cuesta ~1 ms: van en paralelo, con pocos hilos.
STAT_THREADS = 8
_STAT_POOL = ThreadPoolExecutor(max_workers=STAT_THREADS, thread_name_prefix="stat")
# Carpetas de datos de la app: sus archivos no son "música propia".
_DATA_FOLDERS = {"biblioteca", "exportados", "tmp"}


def default_local_dir() -> Path:
    configured = os.environ.get("MUSICA_LOCAL")
    return Path(configured).expanduser() if configured else Path.home() / "Music"


def file_id(rel: str) -> str:
    return hashlib.sha256(rel.encode("utf-8")).hexdigest()[:32]


def _is_real(path: Path) -> bool:
    """Sin enlaces simbólicos (ni junctions) en ningún tramo bajo la raíz ya resuelta."""
    try:
        return path.resolve() == path
    except (OSError, RuntimeError):
        return False


def _stat_or_none(path: Path, follow: bool) -> Optional[os.stat_result]:
    try:
        return os.stat(path, follow_symlinks=follow)
    except (OSError, ValueError):
        return None


def stat_all(paths: list[Path], follow: bool = True) -> list[Optional[os.stat_result]]:
    """Un ``stat`` por ruta, en el mismo orden; ``None`` si no se puede."""
    return list(_STAT_POOL.map(_stat_or_none, paths, repeat(follow)))


class LocalLibrary:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser()
        self._paths: dict[str, str] = {}  # id -> ruta relativa del último recorrido
        self.stats: dict[str, tuple[str, int, int]] = {}  # id -> (ruta, tamaño, mtime)
        self._loudness: dict[tuple, Optional[float]] = {}
        self._peaks: dict[tuple, dict] = {}
        self._measuring = threading.Lock()  # una medición a la vez
        self._drawing = threading.Lock()  # una onda a la vez, sin esperar a las mediciones

    def scan(self) -> dict:
        exists = self.root.is_dir()
        root = self.root.resolve()
        found, truncated = self._walk(root, exists)
        files: list[dict] = []
        paths: dict[str, str] = {}
        stats: dict[str, tuple[str, int, int]] = {}
        full = False
        # Por tandas: con la lista llena no se sigue mirando el resto.
        for start in range(0, len(found), 500):
            batch = found[start:start + 500]
            for (path, rel), info in zip(batch, stat_all([path for path, _ in batch], follow=False)):
                if info is None or not stat.S_ISREG(info.st_mode):
                    continue
                if len(files) >= MAX_FILES:
                    truncated = full = True
                    break
                parent = PurePosixPath(rel).parent.as_posix()
                paths[file_id(rel)] = rel
                stats[file_id(rel)] = (rel, info.st_size, info.st_mtime_ns)
                files.append({
                    "id": file_id(rel), "name": path.name,
                    "folder": "" if parent == "." else parent,
                    "ext": path.suffix.lower().lstrip("."), "size": info.st_size,
                })
            if full:
                break
        self._paths, self.stats = paths, stats
        return {"folder": str(self.root), "exists": exists, "truncated": truncated, "files": files}

    def _walk(self, root: Path, exists: bool) -> tuple[list[tuple[Path, str]], bool]:
        """Candidatos (ruta, ruta relativa) en orden, sin ``stat`` por archivo.

        Sin enlaces: ``is_symlink`` en cada entrada y ``resolve`` por carpeta (las junctions).
        """
        found: list[tuple[Path, str]] = []
        truncated = False
        pending = [(root, 0)] if exists else []
        seen = 0
        while pending and not truncated:
            folder, depth = pending.pop(0)
            try:
                with os.scandir(folder) as iterator:
                    entries = []
                    for entry in iterator:
                        seen += 1
                        if seen > MAX_ENTRIES:
                            truncated = True
                            break
                        entries.append(entry)
            except OSError:  # sin permiso o desapareció
                continue
            is_data_dir = any(entry.name == "musica.db" for entry in entries)
            for entry in sorted(entries, key=lambda item: item.name.casefold()):
                path = Path(entry.path)
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                try:
                    rel = path.relative_to(root).as_posix()
                    rel.encode("utf-8")  # nombres que no son texto no se pueden mostrar
                    if entry.is_dir(follow_symlinks=False):
                        if not _is_real(path):
                            continue
                        if depth >= MAX_DEPTH:
                            truncated = True
                        elif not (is_data_dir and entry.name in _DATA_FOLDERS):
                            pending.append((path, depth + 1))
                        continue
                    ext = path.suffix.lower().lstrip(".")
                    if ext not in safety.MEDIA_EXTS or not entry.is_file(follow_symlinks=False):
                        continue
                except (OSError, UnicodeError):
                    continue
                found.append((path, rel))
        return found, truncated

    def relative(self, ident: str) -> str:
        if ident not in self._paths:  # p. ej. tras reiniciar el servidor
            self.scan()
        rel = self._paths.get(ident)
        if rel is None:
            raise safety.not_found("El archivo no existe.")
        return rel

    def path(self, rel: str) -> Path:
        """Se comprueba otra vez al usarlo: pudo cambiar desde el recorrido."""
        path = self.root.resolve().joinpath(*PurePosixPath(rel).parts)
        if not _is_real(path) or not path.is_file():
            raise safety.SafetyError("El archivo ya no existe o es un enlace.")
        return path

    def loudness(self, ident: str) -> Optional[float]:
        """LUFS integrados del archivo; ``None`` si es silencio."""
        return self.loudness_of(ident, self.path(self.relative(ident)))

    def loudness_of(self, ident: str, path: Path) -> Optional[float]:
        """Lo mismo para cualquier archivo ya validado (también una descarga de la Biblioteca)."""
        with self._measuring:
            stat = path.stat()
            key = (ident, stat.st_mtime_ns, stat.st_size)
            if key not in self._loudness:
                safety.inspect_media(path, "audio")
                value = media.measure_loudness(path, media.Loudness()).input_i
                self._loudness[key] = round(value, 1) if math.isfinite(value) else None
            return self._loudness[key]

    def peaks(self, ident: str) -> dict:
        path = self.path(self.relative(ident))
        stat = path.stat()
        key = (ident, stat.st_mtime_ns, stat.st_size)
        with self._drawing:
            if key not in self._peaks:
                duration = safety.inspect_media(path, "audio").duration
                self._peaks[key] = {"duration": duration, **media.peaks(path, duration)}
            return self._peaks[key]


def output_location(rel: str) -> tuple[list[str], str]:
    """Subcarpetas (las mismas del original, que ya existen) y nombre saneado sin extensión."""
    source = PurePosixPath(rel)
    return list(source.parts[:-1]), safety.sanitize_file_name(source.stem)


def render(
    source: Path,
    tmp_dir: Path,
    item_id: int,
    fmt: str,
    loudness_values: dict,
    report: Callable[..., None],
    cancel: threading.Event,
) -> Path:
    """Iguala el volumen de un archivo propio conservando metadatos y portada."""
    safety.inspect_media(source, "audio")  # extensión, contenedor, tamaño y duración
    tmp_dir.mkdir(parents=True, exist_ok=True)

    def on_progress(stage: str, fraction: Optional[float]) -> None:
        report(stage=stage, progress=fraction)

    cover = None
    if fmt not in ("wav", "webm"):
        cover = safety.extract_cover(source, tmp_dir / f"{item_id}-cover.jpg")
    if loudness_values.get("mode") == "manual":
        loudness = None
        gain = media.Gain(float(loudness_values["gain_db"]))
    else:
        loudness = media.Loudness(
            target_lufs=loudness_values["target_lufs"],
            true_peak=loudness_values.get("true_peak", -1.0),
        )
        gain = None
    measured = None
    if loudness is not None:
        report(stage="measuring", progress=0.0, force=True)
        measured = media.measure_loudness(
            source, loudness, on_progress=on_progress, cancel=cancel
        )
    output = tmp_dir / f"{item_id}.{fmt}"
    report(stage="encoding", progress=0.0, force=True)
    media.export(
        source, output, fmt, cover=cover, loudness=loudness, gain=gain, measured=measured,
        preserve=True, on_progress=on_progress, cancel=cancel,
    )
    return output

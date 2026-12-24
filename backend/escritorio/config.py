"""``config.json``: {"version": 1, "data_dir": "...", "music_dir": "..."}."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional


class Config(NamedTuple):
    data_dir: Path
    music_dir: Path


def escribir_json(ruta: Path, datos: dict) -> None:
    """Escritura atómica en UTF-8."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=".nuevo-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as archivo:
            json.dump(datos, archivo, ensure_ascii=False)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, ruta)
    finally:
        Path(temporal).unlink(missing_ok=True)


def guardar(ruta: Path, config: Config) -> None:
    escribir_json(ruta, {"version": 1, "data_dir": str(config.data_dir),
                         "music_dir": str(config.music_dir)})


def cargar(ruta: Path) -> Optional[Config]:
    """None si falta o no es válida."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
        if datos["version"] != 1:
            return None
        config = Config(Path(datos["data_dir"]), Path(datos["music_dir"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return config if all(p.is_absolute() for p in config) else None

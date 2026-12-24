"""Accesos rápidos persistidos en ``favoritos.json``."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import safety

FAVORITOS_FILE = "favoritos.json"
MAX_FAVORITOS = 100
MAX_FAVORITOS_BYTES = 512 * 1024
MAX_NOMBRE = 120


class Favorito(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(min_length=1, max_length=MAX_NOMBRE)
    url: str = Field(min_length=1, max_length=safety.MAX_URL_LENGTH)


class Favoritos(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    favoritos: list[Favorito] = Field(default_factory=list, max_length=MAX_FAVORITOS)


class FavoritosError(Exception):
    pass


def load_favoritos(data_dir: Path) -> tuple[Favoritos, Optional[str]]:
    path = Path(data_dir) / FAVORITOS_FILE
    if not os.path.lexists(path):
        return Favoritos(), None
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FAVORITOS_BYTES:
            raise FavoritosError("no es un archivo normal de menos de 512 KB")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        favoritos = Favoritos.model_validate(data)
        if favoritos.version != 1:
            raise FavoritosError("la versión no es compatible")
        for item in favoritos.favoritos:
            safety.validate_url(item.url)
        return favoritos, None
    except ValidationError as exc:
        first = exc.errors()[0]
        reason = f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
    except (OSError, ValueError, FavoritosError, RecursionError) as exc:
        reason = str(exc)
    return Favoritos(), f"{FAVORITOS_FILE} tiene un error y no se modifica. {reason}"[:300]


def save_favoritos(data_dir: Path, favoritos: Favoritos) -> None:
    _, warning = load_favoritos(data_dir)
    if warning:
        raise FavoritosError(warning)
    try:
        validated = Favoritos.model_validate(favoritos.model_dump())
        for item in validated.favoritos:
            safety.validate_url(item.url)
    except (ValidationError, safety.ApiError):
        raise FavoritosError("Los accesos rápidos superan los límites o tienen una URL inválida.") from None
    text = json.dumps(validated.model_dump(), ensure_ascii=False, indent=2)
    if len(text.encode("utf-8")) > MAX_FAVORITOS_BYTES:
        raise FavoritosError(f"{FAVORITOS_FILE} superaría 512 KB.")
    path = Path(data_dir) / FAVORITOS_FILE
    partial = path.with_name(FAVORITOS_FILE + ".tmp")
    partial.unlink(missing_ok=True)
    partial.write_text(text + "\n", encoding="utf-8")
    os.replace(partial, path)

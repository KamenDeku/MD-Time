"""Géneros y tags normalizados por canción (spec G4–G5).

Funciones puras, sin red ni base de datos. Todo sale de YouTube
(`youtube_for_track`); la fase 4 guarda con `set_track_genres_and_tags`.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional, Union

from .genres_data import ALIASES, GENRES, JUNK

MAX_USER_GENRES = 5  # géneros que puede fijar el usuario (spec §7)
MAX_GENRE_CHARS = 40
MAX_GENRES = 3  # géneros principales que guarda la app (G5)
MAX_TAGS = 10  # tags del resto que guarda la app (G5)
GENRE_MIN_WEIGHT = 0.3  # umbral para que un tag sea uno de los principales

# Pesos de cada fuente (G4): los candidatos llegan ponderados aquí.
SOURCE_WEIGHTS: dict[str, float] = {
    "youtube_genre": 1.0,
    "youtube_tag": 0.3,
}

# Diccionario efectivo: canónicos + sinónimos (todo ya normalizado).
GENRE_LOOKUP: dict[str, str] = {name: name for name in GENRES} | dict(ALIASES)

_EDGE_PUNCT = " \t\r\n\"'`´.,;:!?¡¿()[]{}<>#*~|-"
_URL_RE = re.compile(r"https?://|www\.|\.(?:com|net|org|io|fm)\b", re.IGNORECASE)
_CTRL_CATEGORIES = ("Cc", "Cf", "Cs")


@dataclass(frozen=True)
class TagRow:
    """Una fila de ``track_tags``: el tag normalizado y de dónde salió."""

    tag: str
    source: str
    weight: float
    is_genre: bool


@dataclass(frozen=True)
class GenreResult:
    genres: tuple[str, ...]  # hasta 3 principales, en orden de peso
    tags: tuple[str, ...]  # hasta 10 del resto (no los principales)
    rows: tuple[TagRow, ...]  # todo lo aceptado, para track_tags


Candidate = Union[str, tuple[str, str], tuple[str, str, float]]


def _has_control(text: str) -> bool:
    return any(unicodedata.category(ch) in _CTRL_CATEGORIES for ch in text)


def normalize(value: object) -> str:
    """NFKC, minúsculas, espacios simples y sin puntuación en los bordes."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = " ".join(text.lower().split())
    return text.strip(_EDGE_PUNCT)


def canonical(value: object) -> Optional[str]:
    """Género canónico si el texto está en el diccionario; si no, ``None``."""
    return GENRE_LOOKUP.get(normalize(value))


def _match_fold(text: str) -> str:
    """Forma plegada solo para comparar nombres (sin tildes ni diacríticos)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def clean_tag(value: object, exclude: Iterable[str] = ()) -> Optional[str]:
    """Tag normalizado que pasa los filtros de G4, o ``None`` si es basura."""
    text = normalize(value)
    if len(text) < 2 or len(text) > MAX_GENRE_CHARS or _has_control(text):
        return None
    if text in JUNK or _URL_RE.search(text):
        return None
    if _match_fold(text) in {
        _match_fold(normalize(item)) for item in exclude if normalize(item)
    }:
        return None
    return text


def youtube_candidates(
    genres: Iterable[object] = (), tags: Iterable[object] = ()
) -> list[tuple[str, str]]:
    """Candidatos de la fuente YouTube: género (1.0) y tags crudos (0.3)."""
    found: list[tuple[str, str]] = [(str(g), "youtube_genre") for g in genres if g]
    found += [(str(t), "youtube_tag") for t in tags if t]
    return found


def combine(
    candidates: Iterable[Candidate] = (),
    *,
    exclude: Iterable[str] = (),
    genres_limit: int = MAX_GENRES,
    tags_limit: int = MAX_TAGS,
) -> GenreResult:
    """Normaliza, filtra, pondera y elige géneros principales y tags (G4–G5).

    ``candidates``: ``(tag, source[, peso])``; sin peso, 1.0. El peso final
    de un tag suma las fuentes (tope 1.0). Las fuentes desconocidas se ignoran.
    """
    excluded = [normalize(item) for item in exclude if normalize(item)]
    weights: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    sources: dict[str, dict[str, float]] = {}
    for candidate in candidates:
        if isinstance(candidate, str):
            raw, source, own = candidate, "youtube_tag", 1.0
        elif len(candidate) >= 3:  # type: ignore[arg-type]
            raw, source, own = candidate[0], candidate[1], float(candidate[2])  # type: ignore[index]
        else:
            raw, source, own = candidate[0], candidate[1], 1.0  # type: ignore[index]
        factor = SOURCE_WEIGHTS.get(source)
        if factor is None:
            continue
        cleaned = clean_tag(raw, excluded)
        if cleaned is None:
            continue
        tag = GENRE_LOOKUP.get(cleaned, cleaned)
        contribution = round(factor * min(max(own, 0.0), 1.0), 4)
        if contribution <= 0:
            continue
        weights[tag] = min(round(weights.get(tag, 0.0) + contribution, 4), 1.0)
        first_seen.setdefault(tag, len(first_seen))
        per_source = sources.setdefault(tag, {})
        per_source[source] = max(per_source.get(source, 0.0), contribution)
    ordered = sorted(weights, key=lambda tag: (-weights[tag], first_seen[tag]))

    genres: list[str] = []
    for tag in ordered:
        if tag in GENRE_LOOKUP and weights[tag] >= GENRE_MIN_WEIGHT:
            genres.append(tag)
            if len(genres) >= genres_limit:
                break
    tags = [tag for tag in ordered if tag not in genres][:tags_limit]

    rows: list[TagRow] = []
    for tag in ordered:
        if tag not in genres and tag not in tags:
            continue
        is_genre = int(tag in GENRE_LOOKUP)
        stored_weights: dict[str, float] = {}
        for source, weight in sources[tag].items():
            # track_tags.source solo admite youtube (más fuentes heredadas de v8).
            stored = "youtube" if source.startswith("youtube") else source
            stored_weights[stored] = max(stored_weights.get(stored, 0.0), weight)
        for source, weight in stored_weights.items():
            rows.append(TagRow(tag=tag, source=source, weight=weight, is_genre=is_genre))
    return GenreResult(genres=tuple(genres), tags=tuple(tags), rows=tuple(rows))


def youtube_for_track(
    *,
    source_meta: object = None,
    tags: object = (),
    title: object = None,
    artist: object = None,
    album: object = None,
    channel: object = None,
) -> GenreResult:
    """Géneros de YouTube de una pista, con las exclusiones de al descargar.

    Acepta ``source_meta`` y ``tags`` como diccionario/iterable o como JSON
    guardado en la base de datos.
    """
    meta: object = source_meta
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError):
            meta = {}
    raw_genres = meta.get("genres") if isinstance(meta, dict) else ()
    if isinstance(raw_genres, str):
        raw_genres = (raw_genres,)
    raw_tags: object = tags
    if isinstance(raw_tags, str):
        try:
            raw_tags = json.loads(raw_tags)
        except (TypeError, ValueError):
            raw_tags = ()
    if not isinstance(raw_tags, (list, tuple)):
        raw_tags = ()
    return combine(
        youtube_candidates(raw_genres or (), raw_tags),
        exclude=[
            str(value)
            for value in (title, artist, album, channel)
            if value
        ],
    )


def sanitize_user_genres(values: Iterable[object]) -> list[str]:
    """Géneros editados por el usuario: normalizados, sin repetir, ≤ 5 de ≤ 40.

    Lanza ``ValueError`` con un mensaje apto para la API si algo no vale.
    """
    if isinstance(values, str) or not isinstance(values, (list, tuple)):
        raise ValueError("«genres» debe ser una lista de textos.")
    clean: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Cada género debe ser texto.")
        text = normalize(value)
        if not text:
            raise ValueError("Un género no puede estar vacío.")
        if _has_control(text):
            raise ValueError("Un género tiene caracteres de control.")
        if len(text) > MAX_GENRE_CHARS:
            raise ValueError(f"Cada género tiene un máximo de {MAX_GENRE_CHARS} caracteres.")
        if text not in clean:
            clean.append(text)
    if len(clean) > MAX_USER_GENRES:
        raise ValueError(f"Máximo {MAX_USER_GENRES} géneros.")
    return clean

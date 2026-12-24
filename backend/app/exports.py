"""Une los trabajos de exportación (§6) con el motor de ``media``."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Callable, Optional

from . import media, safety

_GENRE_ACRONYMS = {"edm", "idm", "ebm", "dj", "uk", "us"}
_GENRE_MINOR = {
    "a", "an", "and", "de", "del", "e", "el", "en", "for", "in",
    "la", "las", "los", "of", "on", "or", "the", "to", "y",
}
_GENRE_SPLIT = re.compile(r"([-&/])")


def _title_piece(piece: str) -> str:
    if not piece:
        return piece
    return piece[0].upper() + piece[1:].lower()


def _title_genre(value: str) -> str:
    words = value.split()
    result: list[str] = []
    for index, word in enumerate(words):
        lower = word.lower()
        if lower in _GENRE_ACRONYMS:
            result.append(lower.upper())
        elif index and lower in _GENRE_MINOR:
            result.append(lower)
        else:
            result.append(
                "".join(
                    part if part in "-&/" else _title_piece(part)
                    for part in _GENRE_SPLIT.split(word)
                )
            )
    return " ".join(result)


def genre_metadata(raw: object) -> str:
    """``tracks.genres`` (JSON de lista) a etiqueta GENRE en formato Título (Q4)."""
    if not isinstance(raw, str):
        return ""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, list):
        return ""
    genres = [_title_genre(item) for item in data if isinstance(item, str) and item.strip()]
    return "; ".join(item for item in genres if item)


def default_base_name(file_name: Optional[str], metadata: dict) -> str:
    """``file_name``, o "<artista> - <título>" (o solo el título), saneado.

    Si no cabe, se recorta el artista y se conserva el título. Igual que ``defaultBaseName``
    en ``frontend/src/lib/format.ts``.
    """
    if not file_name:
        artist, title = metadata.get("artist"), metadata.get("title")
        file_name = _artist_title(artist, title) if artist and title else title
    return safety.sanitize_file_name(file_name or "")


def _fits(text: str) -> bool:
    return (len(text) <= safety.MAX_FILE_NAME
            and len(text.encode("utf-8")) <= safety.MAX_FILE_NAME_BYTES)


def _artist_title(artist: str, title: str) -> str:
    full = f"{artist} - {title}"
    if _fits(safety.clean_name_text(full)):
        return full
    name, song = safety.clean_name_text(artist), safety.clean_name_text(title)
    if not song:
        return full
    tail = f"… - {song}"
    # Un hueco de sobra para el "_" de los nombres reservados de Windows.
    keep = name[:max(safety.MAX_FILE_NAME - len(tail) - 1, 0)]
    while keep and len(f"{keep}{tail}".encode("utf-8")) >= safety.MAX_FILE_NAME_BYTES:
        keep = keep[:-1]
    if len(keep) < len(name):
        # Mejor en una coma que a mitad de un nombre.
        comma = max(name[:len(keep) + 1].rfind(mark) for mark in ",、，")
        if comma > 0:
            keep = keep[:comma]
    keep = keep.rstrip(" .,、，&-")
    return f"{keep}{tail}" if keep else song


def _metadata_text(value: Optional[str]) -> str:
    """Texto de etiqueta saneado; lo raro se recorta en vez de romper el export."""
    text = str(value or "")
    try:
        return safety.sanitize_metadata(text, "canal")
    except safety.ApiError:
        return " ".join(text.split())[:safety.MAX_METADATA]


def channel_tags(track: dict) -> dict:
    """Etiquetas del canal de una descarga: ``album_artist`` y ``comment``."""
    name = _metadata_text(track.get("channel"))
    if not name:
        return {}
    url = _metadata_text(track.get("channel_url"))
    comment = f"Canal: {name} - {url}" if url else f"Canal: {name}"
    return {"album_artist": name, "comment": _metadata_text(comment)}


def render(
    root: Path,
    tmp_dir: Path,
    item_id: int,
    track: dict,
    fmt: str,
    spec: dict,
    params: dict,
    report: Callable[..., None],
    cancel: threading.Event,
    measurements: dict,
) -> Path:
    """Genera un formato en ``tmp_dir``; ``measurements`` evita medir dos veces."""
    source = safety.track_file(root, track["id"], track["file_name"])
    if not source.is_file():
        raise safety.SafetyError("El archivo original ya no existe.")
    trim = tuple(spec["trim"]) if spec.get("trim") else None

    cover = None
    if params.get("cover"):
        for name in ("cover-user.jpg", "cover.jpg"):
            candidate = safety.track_file(root, track["id"], name)
            if candidate.is_file():
                cover = candidate
                break

    def on_progress(stage: str, fraction: Optional[float]) -> None:
        report(stage=stage, progress=fraction)

    loudness = measured = gain = None
    volume = params.get("loudness")
    if volume:
        if volume.get("mode") == "manual":
            gain = media.Gain(float(volume["gain_db"]))
        else:
            loudness = media.Loudness(
                target_lufs=volume["target_lufs"], true_peak=volume.get("true_peak", -1.0)
            )
        key = (track["id"], trim)
        if loudness is not None and key not in measurements:
            report(stage="measuring", progress=0.0, force=True)
            measurements[key] = media.measure_loudness(
                source, loudness, trim=trim, on_progress=on_progress, cancel=cancel
            )
        if loudness is not None:
            measured = measurements[key]

    tmp_dir.mkdir(parents=True, exist_ok=True)
    output = tmp_dir / f"{item_id}.{fmt}"
    report(stage="encoding", progress=0.0, force=True)
    metadata = dict(spec.get("metadata") or {})
    genre = genre_metadata(track.get("genres"))
    if genre and "genre" not in metadata:
        metadata["genre"] = genre
    channel = channel_tags(track)
    if channel:
        metadata.update(channel)
        if not metadata.get("artist"):
            metadata["artist"] = channel["album_artist"]
    media.export(
        source, output, fmt, trim=trim, metadata=metadata, cover=cover,
        loudness=loudness, measured=measured, gain=gain, on_progress=on_progress, cancel=cancel,
    )
    return output

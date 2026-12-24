"""Convierte a FLAC la música local y completa sus metadatos (fase 10).

Es irreversible y no hay respaldo: se escribe un temporal en la misma carpeta, se
comprueba que el audio decodificado sea idéntico y solo entonces se elimina el
original. Un FLAC ya existente se actualiza sobre una copia, sin recodificar.
El original nunca se borra ni se pisa por su nombre: antes se aparta a un nombre
de cuarentena (``.mdtime-<id>.orig``) y se comprueba que sea el mismo archivo.
Ante cualquier duda el archivo se omite y queda como estaba.
"""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import threading
import unicodedata
import uuid
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.wave import WAVE

from . import identify, media, naming, safety
from .db import Database
from .local import LocalLibrary, _is_real
from .renamer import Skip, _move, _same

SOURCE_EXTS = ("wav", "mp3", "m4a")
LISTED_EXTS = SOURCE_EXTS + ("flac",)
# Campo de la API -> comentario Vorbis.
FIELDS = {
    "title": "TITLE", "artist": "ARTIST", "album": "ALBUM",
    "album_artist": "ALBUMARTIST", "comment": "COMMENT",
}
NOTE_MAX = 1024  # bytes: de sobra para un nombre de archivo
MARGIN = 100 * 1024**2  # espacio que siempre debe quedar libre
LOSSY_GROWTH = 8  # un MP3/M4A en FLAC ocupa como mucho esto veces más
TEMP_RE = re.compile(r"^\.mdtime-[0-9a-f]{32}\.part$")
# Original apartado y, al lado, su nombre de verdad: la limpieza nunca los borra a ciegas.
HELD_RE = re.compile(r"^\.mdtime-[0-9a-f]{32}\.(?:orig|name)$")
COVER_ID_RE = re.compile(r"^[0-9a-f]{32}$")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

FetchThumbnail = Callable[[str], bytes]  # id de video -> bytes de la miniatura

_JUNK_TAGS = {"major_brand", "minor_version", "compatible_brands", "encoder"}
_MULTI_FRAMES = {"TPE1": "ARTIST", "TPE2": "ALBUMARTIST", "TCOM": "COMPOSER", "TCON": "GENRE"}
_TAG_NAMES = {"track": "TRACKNUMBER", "disc": "DISCNUMBER", "album_artist": "ALBUMARTIST"}


def _cp1252(error: UnicodeDecodeError) -> tuple[str, int]:
    bad = error.object[error.start:error.end]
    return bad.decode("cp1252", "replace"), error.end


codecs.register_error("mdtime-cp1252", _cp1252)


def _plain(text: str) -> str:
    """Para buscar: sin mayúsculas ni acentos."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------

def _probe(path: Path) -> dict:
    """Como ``safety.ffprobe_json`` pero sin estropear etiquetas que no son UTF-8."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
         "-format_whitelist", safety.MEDIA_DEMUXERS, "-of", "json=string_validation=ignore",
         "-show_format", "-show_streams", f"file:{path}"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=False,
    )
    if result.returncode != 0:
        raise Skip("ffprobe no reconoce el archivo.")
    return json.loads(result.stdout.decode("utf-8", "mdtime-cp1252"))


def _audio_stream(data: dict) -> dict:
    streams = data.get("streams") or []
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if len(audio) != 1:
        raise Skip("El archivo no tiene exactamente una pista de audio.")
    if any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
           for s in streams):
        raise Skip("El archivo tiene video.")
    return audio[0]


def _packet_seconds(path: Path) -> float:
    """Duración según los paquetes del origen: no depende de lo que diga la cabecera."""
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
             "-format_whitelist", safety.MEDIA_DEMUXERS, "-select_streams", "a:0",
             "-show_entries", "packet=duration_time", "-of", "csv=p=0", f"file:{path}"],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
            timeout=600, check=False,
        )
        output.seek(0)
        total = 0.0
        for line in output:
            try:
                total += float(line.strip().rstrip(b","))
            except ValueError:
                continue
    if result.returncode != 0 or total <= 0:
        raise Skip("No se pudo comprobar la duración del original.")
    return total


def _pcm(path: Path, sample: str, cancel: threading.Event, strict: bool = False) -> tuple[str, int]:
    """``(md5, bytes)`` del audio decodificado como ``pcm_<sample>``."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *(["-xerror"] if strict else []),
           *media._input(path), "-map", "0:a:0", "-c:a", f"pcm_{sample}", "-f", sample, "pipe:1"]
    digest, size = hashlib.md5(), 0
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    try:
        while chunk := proc.stdout.read(1 << 20):
            if cancel.is_set():
                raise media.Cancelled()
            digest.update(chunk)
            size += len(chunk)
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    if proc.returncode != 0 or size == 0:
        raise Skip("No se pudo decodificar el audio.")
    return digest.hexdigest(), size


def _check_wav(path: Path) -> None:
    """Un WAV mal cerrado puede esconder audio que ffmpeg no lee: entonces no se toca."""
    size = path.stat().st_size
    with path.open("rb") as handle:
        head = handle.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            raise Skip("WAV con un formato especial (no es RIFF).")
        position, data_chunks = 12, 0
        while position + 8 <= size:
            handle.seek(position)
            name, length = struct.unpack("<4sI", handle.read(8))
            if not all(32 <= byte < 127 for byte in name):
                break
            data_chunks += name == b"data"
            position += 8 + length + (length & 1)
        handle.seek(min(position, size))
        rest = handle.read(3)
    if data_chunks != 1 or (size - position > 4096 and rest != b"ID3"):
        raise Skip("El WAV tiene datos que no se leerían (¿está dañado?).")


def _tags(data: dict, source: Path, ext: str) -> dict[str, list[str]]:
    """Etiquetas del original como comentarios Vorbis."""
    tags: dict[str, list[str]] = {}
    for key, value in ((data.get("format") or {}).get("tags") or {}).items():
        low = key.lower()
        if low in _JUNK_TAGS:
            continue
        name = _TAG_NAMES.get(low) or ("LYRICS" if low.startswith("lyrics") else low.upper())
        name = "".join(c if " " <= c <= "}" and c != "=" else "_" for c in name)
        tags.setdefault(name, []).append(str(value))
    if ext in ("mp3", "wav"):  # ffmpeg solo lee el primer valor de una etiqueta múltiple
        try:
            frames = ID3(source) if ext == "mp3" else WAVE(source).tags
            for key, name in _MULTI_FRAMES.items():
                values = [str(v) for frame in (frames.getall(key) if frames is not None else [])
                          for v in frame.text]
                if len(values) > 1:
                    tags[name] = values
        except mutagen.MutagenError:
            pass
    if ext == "m4a":  # ffmpeg no lee los átomos libres de iTunes
        try:
            for key, values in (MP4(source).tags or {}).items():
                if key.startswith("----:"):
                    name = key.rsplit(":", 1)[-1].upper().replace("=", "_")
                    tags.setdefault(name, [bytes(v).decode("utf-8", "replace") for v in values])
        except mutagen.MutagenError:
            pass
    return tags


def _picture(data: bytes, mime: str, kind: int = 3, desc: str = "") -> Picture:
    picture = Picture()
    picture.data, picture.mime, picture.type, picture.desc = data, mime, kind, desc
    return picture


def _pictures(data: dict, source: Path, ext: str) -> list[Picture]:
    """Las portadas originales, con sus mismos bytes."""
    found: list[Picture] = []
    try:
        if ext == "m4a":
            for cover in (MP4(source).tags or {}).get("covr", []):
                png = cover.imageformat == MP4Cover.FORMAT_PNG
                found.append(_picture(bytes(cover), "image/png" if png else "image/jpeg"))
        else:
            frames = ID3(source) if ext == "mp3" else WAVE(source).tags
            for apic in frames.getall("APIC") if frames is not None else []:
                found.append(_picture(apic.data, apic.mime, int(apic.type), apic.desc))
    except mutagen.MutagenError:
        pass  # sin etiquetas legibles: la comprobación de abajo decide
    has_art = any(s.get("disposition", {}).get("attached_pic") for s in data.get("streams") or [])
    if has_art and not found:
        raise Skip("No se pudo leer la portada que ya tiene.")
    return found


def read_tags(path: Path) -> dict:
    """Metadatos actuales, para rellenar el formulario."""
    data = _probe(path)
    tags = {k.lower(): v for k, v in ((data.get("format") or {}).get("tags") or {}).items()}
    if path.suffix.lower() == ".flac":  # ffprobe traduce algunos nombres
        tags.setdefault("comment", tags.get("description"))
    has_cover = any(s.get("disposition", {}).get("attached_pic") for s in data.get("streams") or [])
    return {
        **{field: tags.get(field) for field in FIELDS},
        "has_cover": has_cover,
        "duration": safety._positive_float((data.get("format") or {}).get("duration")),
    }


# ---------------------------------------------------------------------------
# Un archivo
# ---------------------------------------------------------------------------

def _target_format(stream: dict) -> tuple[str, str, int]:
    """``(sample_fmt del FLAC, PCM con el que se compara, bytes por muestra)``."""
    codec = str(stream.get("codec_name") or "")
    bits = int(stream.get("bits_per_raw_sample") or stream.get("bits_per_sample") or 0)
    if codec.startswith(("pcm_f", "pcm_s24", "pcm_s32", "pcm_s64")) or (codec == "alac" and bits > 16):
        return "s32", "f64le", 3  # f64 representa exacto cualquier entero o flotante
    if codec in ("pcm_u8", "pcm_s16le", "pcm_s16be", "alac", "flac"):
        return "s16", "f64le", 2
    return "s16", "s16le", 2  # con pérdida: el PCM de 16 bits que sonaría al reproducir


def _lossy_reason(stream: dict) -> str:
    codec = str(stream.get("codec_name") or "")
    if codec.startswith("pcm_f"):
        return "Audio en coma flotante que FLAC no puede guardar sin pérdida."
    if codec.startswith(("pcm_s32", "pcm_s64")) or codec == "alac":
        return "Usa más de 24 bits: FLAC no puede guardarlo sin pérdida."
    return "El audio del FLAC no es idéntico al original."


def _write_tags(temp: Path, tags: dict, fields: dict, pictures: list, cover: Optional[Path]) -> None:
    audio = FLAC(temp)
    if audio.tags is None:
        audio.add_tags()
    for name, values in tags.items():
        audio.tags[name] = values
    for field, value in fields.items():
        if field == "comment" and "DESCRIPTION" in audio.tags:  # así lo nombran otros programas
            del audio.tags["DESCRIPTION"]
        audio.tags[FIELDS[field]] = [value]
    if pictures or cover is not None:
        if cover is not None:  # reemplaza la portada; el resto de imágenes se queda
            pictures = [p for p in pictures if p.type not in (0, 3)]
            pictures.insert(0, _picture(cover.read_bytes(), "image/jpeg"))
        audio.clear_pictures()
        for picture in pictures:
            audio.add_picture(picture)
    audio.save()


def _sync(path: Path) -> None:
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _check_free(folder: Path, needed: int) -> None:
    if shutil.disk_usage(folder).free < needed + MARGIN:
        raise Skip("No hay espacio libre suficiente.")


def _convert(source: Path, temp: Path, fields: dict, cover: Optional[Path], report, cancel) -> None:
    ext = source.suffix.lower().lstrip(".")
    safety.inspect_media(source, "audio")
    if ext == "wav":
        _check_wav(source)
    data = _probe(source)
    stream = _audio_stream(data)
    sample_fmt, compare, width = _target_format(stream)
    rate, channels = int(stream["sample_rate"]), int(stream["channels"])
    tags = _tags(data, source, ext)
    pictures = _pictures(data, source, ext)
    seconds = _packet_seconds(source)
    _check_free(source.parent, int(seconds * rate * channels * width))

    report(stage="encoding", progress=0.0, force=True)
    media._run(
        [*media._input(source), "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
         "-c:a", "flac", "-compression_level", "5", "-sample_fmt", sample_fmt,
         "-f", "flac", "-n", f"file:{temp}"],
        "encoding", seconds,
        lambda stage, fraction: report(stage=stage, progress=fraction), cancel,
    )
    _write_tags(temp, tags, fields, pictures, cover)

    report(stage="verifying", progress=None, force=True)
    result = _probe(temp)
    made = _audio_stream(result)
    if (result["format"].get("format_name") != "flac"
            or (int(made["sample_rate"]), int(made["channels"])) != (rate, channels)):
        raise Skip("El FLAC no salió con el formato esperado.")
    original = _pcm(source, compare, cancel)
    if _pcm(temp, compare, cancel, strict=True) != original:
        raise Skip(_lossy_reason(stream))
    decoded = original[1] / ({"f64le": 8, "s16le": 2}[compare] * channels * rate)
    tolerance = 0.05 if compare == "f64le" else 0.25  # MP3/AAC llevan relleno en los extremos
    if (abs(float(result["format"]["duration"]) - decoded) > 0.01
            or abs(seconds - decoded) > tolerance):
        raise Skip("La duración no coincide (¿el original está dañado?).")


def _update_flac(source: Path, temp: Path, fields: dict, cover: Optional[Path], report, cancel) -> None:
    safety.inspect_media(source, "audio")
    before = _audio_stream(_probe(source))
    _check_free(source.parent, source.stat().st_size)
    report(stage="encoding", progress=None, force=True)
    shutil.copyfile(source, temp)
    pictures = list(FLAC(temp).pictures) if cover is not None else []
    _write_tags(temp, {}, fields, pictures, cover)
    report(stage="verifying", progress=None, force=True)
    after = _audio_stream(_probe(temp))
    same = ("sample_rate", "channels", "duration_ts")
    if ([before.get(k) for k in same] != [after.get(k) for k in same]
            or _pcm(source, "f64le", cancel, strict=True) != _pcm(temp, "f64le", cancel, strict=True)):
        raise Skip("El audio cambió al escribir los metadatos.")


def _unchanged(library: LocalLibrary, spec: dict) -> Path:
    source = library.path(spec["rel"])  # sin enlaces y dentro de la carpeta
    info = source.stat()
    if ((info.st_size, info.st_mtime_ns) != (spec["size"], spec["mtime_ns"])
            or source.name not in os.listdir(source.parent)):
        raise Skip("El archivo cambió desde que se listó.")
    return source


def _free_name(target: Path) -> None:
    if any(_same(name) == _same(target.name) for name in os.listdir(target.parent)):
        raise Skip("Ya existe un .flac con ese nombre.")


def _identity(path: Path) -> tuple[int, int, int, int]:
    info = os.lstat(path)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _regular(path: Path) -> bool:
    """Archivo normal, mirado sin seguir enlaces (ni reparse points de Windows)."""
    info = os.lstat(path)
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISREG(info.st_mode) and not reparse


def _read_note(path: Path) -> str:
    """El nombre guardado en un ``.name``; vacío si no es de fiar."""
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    try:
        if not _regular(path):
            return ""
        with os.fdopen(os.open(path, flags), "rb") as handle:
            data = handle.read(NOTE_MAX + 1)
    except OSError:
        return ""
    return os.fsdecode(data) if len(data) <= NOTE_MAX else ""


def _give_back(held: Path, source: Path) -> None:
    """Devuelve el original a su nombre sin pisar lo que haya aparecido allí."""
    try:
        _move(held, source)
    except (Skip, OSError):
        raise Skip(f"No se pudo devolver el original; quedó guardado como {held.name}.") from None


def _replace_original(source: Path, temp: Path, target: Path, identity: tuple) -> None:
    """Pone ``temp`` en ``target`` y elimina el original solo si sigue siendo el mismo."""
    held = source.with_name(f".mdtime-{uuid.uuid4().hex}.orig")
    note = held.with_suffix(".name")  # permite devolverlo tras una caída
    try:
        note.write_bytes(os.fsencode(source.name))
        _sync(note)
        try:
            os.rename(source, held)
        except OSError:  # en Windows, si está abierto
            raise Skip("No se pudo eliminar el original (¿está abierto?).") from None
        try:
            if _identity(held) != identity:
                raise Skip("El archivo cambió desde que se listó.")
            _move(temp, target)  # nunca sobrescribe, tampoco al actualizar un FLAC
        except BaseException:
            _give_back(held, source)
            raise
        try:
            os.unlink(held)
        except OSError:
            try:
                target.unlink()
            except OSError:
                pass
            _give_back(held, source)
            raise Skip("No se pudo eliminar el original (¿está abierto?).") from None
    finally:
        try:
            if not os.path.lexists(held):
                note.unlink(missing_ok=True)
        except OSError:
            pass


def recover(root: Path) -> list[tuple[str, str]]:
    """Originales apartados por una caída: vuelven a su nombre si está libre.

    Devuelve ``(ruta relativa, motivo)`` de los que se quedan como están.
    """
    left: list[tuple[str, str]] = []
    root = Path(root).resolve()
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        entries = dirs + names  # una carpeta con nombre de apartado también se informa
        dirs[:] = [d for d in dirs if not d.startswith(".") and _is_real(here / d)]
        for name in entries:
            if not HELD_RE.match(name):
                continue
            path = here / name
            try:
                if name.endswith(".name"):
                    if os.path.lexists(path.with_suffix(".orig")) or not os.path.lexists(path):
                        continue  # se decide con su .orig, o ya se fue con él
                    if _regular(path):
                        path.unlink(missing_ok=True)  # sobra: el original no llegó a apartarse o ya volvió
                        continue
                    reason = f"No es un archivo normal y no se tocó: {name}."
                elif not _regular(path):
                    reason = f"Original apartado que no es un archivo normal: {name}."
                else:
                    original = _read_note(path.with_suffix(".name"))
                    # El nombre se lee de un archivo: solo vale un nombre suelto y admitido.
                    if (Path(original).name != original or original.startswith(".")
                            or Path(original).suffix.lower().lstrip(".") not in LISTED_EXTS):
                        reason = f"Original apartado sin nombre conocido: {name}."
                    else:
                        _move(path, here / original)
                        path.with_suffix(".name").unlink(missing_ok=True)
                        continue
            except Skip:
                reason = f"Original apartado: ya hay otro archivo llamado {original}."
            except (OSError, ValueError):
                reason = f"No se pudo devolver el original apartado {name}."
            left.append((path.relative_to(root).as_posix(), reason))
    return left


def process(
    library: LocalLibrary,
    spec: dict,
    cover: Optional[Path],
    report: Callable[..., None],
    cancel: threading.Event,
    commit: threading.RLock,
) -> str:
    """Convierte o actualiza un archivo y devuelve su ruta relativa final."""
    source = _unchanged(library, spec)
    identity = _identity(source)
    ext = source.suffix.lower().lstrip(".")
    if ext not in LISTED_EXTS:
        raise Skip("Formato no admitido: solo WAV, MP3, M4A y FLAC.")
    fields = spec.get("fields") or {}
    converting = ext != "flac"
    if not converting and not fields and cover is None:
        raise Skip("No hay nada que cambiar.")
    target = source.with_suffix(".flac") if converting else source
    if converting:
        _free_name(target)

    for stale in source.parent.iterdir():  # restos de una caída: nada más usa ese nombre
        if TEMP_RE.match(stale.name) and _regular(stale):
            stale.unlink(missing_ok=True)
    temp = source.with_name(f".mdtime-{uuid.uuid4().hex}.part")
    try:
        work = _convert if converting else _update_flac
        work(source, temp, fields, cover, report, cancel)
        _sync(temp)
        with commit:  # cancelar llega antes de tocar el original, o ya no lo detiene
            if cancel.is_set():
                raise media.Cancelled()
            _unchanged(library, spec)
            if converting:
                _free_name(target)
            _replace_original(source, temp, target, identity)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return PurePosixPath(spec["rel"]).with_name(target.name).as_posix()


# ---------------------------------------------------------------------------
# El servicio
# ---------------------------------------------------------------------------

class FlacService:
    """Lo que la API y el hilo de trabajos comparten: listado, portadas y candidatos."""

    def __init__(self, db: Database, library: LocalLibrary, data_dir: Path,
                 fetch_thumbnail: FetchThumbnail) -> None:
        self._db = db
        self.library = library
        self.data_dir = Path(data_dir)
        self._fetch = fetch_thumbnail
        self._seen: dict[str, tuple[str, int, int]] = {}  # id -> (ruta, tamaño, mtime)

    def list(self, query: str = "", exts: Optional[list[str]] = None) -> dict:
        scan = self.library.scan()
        self._seen = self.library.stats
        words = _plain(query).split()
        wanted = set(exts or LISTED_EXTS)
        files = [
            f for f in scan["files"]
            if f["ext"] in wanted and f["ext"] in LISTED_EXTS
            and all(word in _plain(f"{f['folder']} {f['name']}") for word in words)
        ]
        counts = {ext: sum(f["ext"] == ext for f in scan["files"]) for ext in LISTED_EXTS}
        free = shutil.disk_usage(self.library.root).free if scan["exists"] else 0
        return {**scan, "files": files, "counts": counts, "free": free}

    def seen(self, ident: str) -> tuple[str, int, int]:
        if ident not in self._seen:
            raise safety.ApiError(409, "conflict", "Actualiza la lista de archivos.")
        return self._seen[ident]

    def tags(self, ident: str) -> dict:
        path = self.library.path(self.library.relative(ident))
        try:
            return read_tags(path)
        except (Skip, subprocess.SubprocessError, ValueError) as exc:
            raise safety.ApiError(409, "conflict", str(exc)) from None

    def candidates(self, engine: naming.Engine, idents: list[str]) -> list[dict]:
        """Lo ya buscado, sin salir a la red. Nada se elige solo."""
        found = []
        for ident in idents:
            stem = identify.stem_of(self.seen(ident)[0])
            query = identify.clean_query(stem)
            results = self._db.get_search(naming.fold(query)) if query else []
            proposal = engine.propose(naming.Signals(title=stem))
            proposal, _, _ = identify.overlay(engine, self._db, stem, proposal, True)
            candidates = []
            for result in results or []:
                video = video_id(result.get("url"))
                if video:
                    candidates.append({
                        "video_id": video,
                        "title": result.get("title"),
                        "channel": result.get("channel"),
                        "url": f"https://www.youtube.com/watch?v={video}",
                        "thumbnail": f"https://i.ytimg.com/vi/{video}/mqdefault.jpg",
                    })
            found.append({"id": ident, "searched": results is not None,
                          "origin": proposal.origin, "candidates": candidates})
        return found

    # -- portadas ---------------------------------------------------------------
    def cover_file(self, cover_id: str) -> Path:
        path = self.data_dir / "tmp" / "flac-covers" / f"{cover_id}.jpg"
        if not COVER_ID_RE.match(cover_id) or not path.is_file():
            raise safety.not_found("La imagen ya no está; súbela otra vez.")
        return path

    def save_upload(self, data: bytes) -> str:
        cover_id = uuid.uuid4().hex
        folder = self.data_dir / "tmp" / "flac-covers"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            _to_jpeg(data, folder, cover_id)
        except (safety.SafetyError, subprocess.SubprocessError):
            raise safety.bad_request(
                "invalid_request", "La portada debe ser JPG, PNG o WebP de hasta 5 MB (4096×4096)."
            ) from None
        return cover_id

    def cover_for(self, spec: dict, work: Path) -> Optional[Path]:
        """La portada elegida; la miniatura se baja ahora, al aplicar."""
        if spec.get("cover_id"):
            return self.cover_file(spec["cover_id"])
        video = spec.get("video_id")
        if not video:
            return None
        work.mkdir(parents=True, exist_ok=True)
        done = work / f"{video}.jpg"
        if done.is_file():
            return done
        try:
            return _to_jpeg(self._fetch(video), work, video)
        except (OSError, safety.SafetyError, subprocess.SubprocessError, ValueError):
            raise Skip("No se pudo bajar la portada; el archivo no se tocó.") from None

    def process(self, spec: dict, work: Path, report, cancel, commit) -> str:
        rel = process(self.library, spec, self.cover_for(spec, work), report, cancel, commit)
        self._db.move_music_export(spec["rel"], rel)  # una exportación convertida sigue siendo suya
        return rel


def _to_jpeg(data: bytes, folder: Path, name: str) -> Path:
    """Valida por bytes mágicos y tamaño y vuelve a codificar a JPEG."""
    ext = safety.image_extension(data)
    if ext is None or len(data) > safety.MAX_COVER_BYTES:
        raise safety.SafetyError("La imagen no es válida.")
    source = folder / f"{name}.entrada.{ext}"
    source.write_bytes(data)
    try:
        return safety.convert_thumbnail(source, folder / f"{name}.jpg", safety.COVER_SCALE)
    finally:
        source.unlink(missing_ok=True)


def video_id(url: object) -> Optional[str]:
    """El id de un enlace de YouTube, o ``None``."""
    match = re.match(
        r"https?://(?:(?:www\.|m\.|music\.)?youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/)|youtu\.be/)"
        r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])",
        url if isinstance(url, str) else "",
    )
    return match.group(1) if match else None


def estimate_space(specs: list[dict]) -> int:
    """Bytes libres que pide el lote: lo que crece más el temporal más grande."""
    growth, largest = 0, 0
    for spec in specs:
        ext = PurePosixPath(spec["rel"]).suffix.lower()
        size = spec["size"]
        out = size * LOSSY_GROWTH if ext in (".mp3", ".m4a") else size
        growth += out - size
        largest = max(largest, out)
    return growth + largest + MARGIN

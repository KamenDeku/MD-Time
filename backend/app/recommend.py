"""Música parecida a lo que ya tienes, leída del Mix de YouTube.

Para cada semilla (una pista que viene de YouTube) se lee su Mix (``list=RD<id>``)
con yt-dlp, sin bajar medios y sin cookies. Lo que varias semillas recomiendan
sube en la lista. Solo se *muestra*, con un link para escucharla: no se crean
trabajos ni se descarga nada.

Límites conocidos del nombre: el artista sale del título «Artista - Canción» o del
canal (sin «- Topic», «VEVO» ni «Official»). Un canal «X and Y» se toma entero; para
el tope por artista se cuenta también cada nombre suelto (separado por «,», «&»,
«and», «feat.» o «/»), así que un «Simon» solo y «Simon and Garfunkel» comparten
cupo. Un canal de sello o de agregador sin «Artista - » en el título da el nombre del
canal como artista, y esa canción puede no coincidir con la de la biblioteca.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Callable, Iterable, Optional

from . import identify, naming, safety
from .db import Database, utc_now
from .safety import ApiError

if TYPE_CHECKING:
    from .jobs import EventBus
    from .local import LocalLibrary

PAUSE = 1.5  # segundos entre lecturas reales (≥ 1; las pruebas lo bajan)
MAX_SEEDS = 20
MAX_RESULTS = 30
MAX_PER_ARTIST = 2
MAX_FAILURES = 3  # lecturas seguidas fallidas antes de parar
CACHE_HOURS = 24
MIX_SIZE = 25  # posiciones que cuenta el puntaje (igual que downloads.MIX_LIMIT)
MIN_DURATION = 30.0
MAX_DURATION = 20 * 60.0
MAX_TEXT = 120
SCOPES = ("track", "job", "library")

logger = logging.getLogger("musica.recommend")

MixReader = Callable[[str], list]  # id de video -> [{"id", "title", "channel", "duration", ...}]

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_BRACKET_WORDS = (
    r"official|oficial|officiel|video|vídeo|videoclip|clip|audio|lyrics?|letra|visuali[sz]er|"
    r"hd|hq|4k|8k|mv|m/v|remaster\w*|explicit|subtitulad\w*|sub\s+\w+|music"
)
_NOISE = (
    re.compile(r"【[^】]*】"),
    re.compile(rf"[\[(（][^\[\]()（）]*\b(?:{_BRACKET_WORDS})\b[^\[\]()（）]*[\])）]", re.IGNORECASE),
    re.compile(
        r"\s*[-–—|]\s*(?:official\s+(?:music\s+)?(?:video|audio|lyric\s+video|visuali[sz]er)"
        r"|(?:lyric|music)\s+video|video\s+oficial|audio\s+oficial|lyrics?)\s*$",
        re.IGNORECASE,
    ),
)
_FEAT = re.compile(r"\s*[\[(（]\s*(?:feat|ft|featuring|con)\b[^\[\]()（）]*[\])）]", re.IGNORECASE)
_CREDITS = re.compile(r"\s*(?:,|&|;|/|\band\b|\bfeat\.?|\bft\.?|\bfeaturing\b)\s*", re.IGNORECASE)
_LOCAL_ID = re.compile(r"\[([A-Za-z0-9_-]{11})\]")
_TRACK_NUMBER = re.compile(r"^\s*\d{1,3}\s*(?:[.)]|\s-)\s+")
_REMOVED = frozenset({"[private video]", "[deleted video]", "private video", "deleted video"})
_BAD_AVAILABILITY = frozenset({"private", "needs_auth", "premium_only", "subscriber_only"})
_LIVE = frozenset({"is_live", "is_upcoming", "was_live", "post_live"})


def youtube_url(video_id: str) -> str:
    """El link de escucha siempre se arma aquí con un id ya validado."""
    if not _VIDEO_ID.fullmatch(video_id):
        raise ValueError("id de video no válido")
    return f"https://www.youtube.com/watch?v={video_id}"


# ---------------------------------------------------------------------------
# Texto y nombres
# ---------------------------------------------------------------------------

def _text(value: Any, limit: int = MAX_TEXT) -> str:
    """Texto recortado, en una línea y sin caracteres de control ni de formato."""
    if not isinstance(value, str):
        return ""
    plain = "".join(" " if ch.isspace() else ch for ch in value if unicodedata.category(ch)[0] != "C" or ch.isspace())
    return " ".join(plain.split())[:limit].strip()


def clean_title(title: str) -> str:
    text = _text(title, 300)
    previous = None
    while text != previous:
        previous = text
        for pattern in _NOISE:
            text = pattern.sub(" ", text)
        text = " ".join(text.split()).strip(" -–—|/")
    return text


def clean_channel(channel: str) -> str:
    text = _text(channel, 300)
    text = re.sub(r"\s*-\s*Topic$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=\S)VEVO$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:official|oficial)(?:\s+(?:channel|artist|music|canal))?$", "", text, flags=re.IGNORECASE)
    return text.strip(" -–—|")


def _is_topic(channel: str) -> bool:
    return bool(re.search(r"\s-\s*Topic$", _text(channel, 300), re.IGNORECASE))


_QUOTED = re.compile(r"^(.*?)[「『]([^」』]+)[」』]")
_OPEN, _CLOSE = "([（【「『", ")]）】」』"


def _split_dash(song: str) -> Optional[tuple[str, str]]:
    """Parte en el primer « - » que no esté dentro de paréntesis, corchetes ni comillas."""
    depth = 0
    for index, char in enumerate(song):
        if char in _OPEN:
            depth += 1
        elif char in _CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0 and song.startswith(" - ", index):
            left, right = song[:index].strip(), song[index + 3:].strip()
            return (left, right) if left and right else None
    return None


def parse_song(title: str, channel: str) -> tuple[str, str]:
    """``(artista, canción)`` de un título de YouTube y su canal; vacíos si no se sabe."""
    artist = clean_channel(channel)
    quoted = _QUOTED.match(_text(title, 300))
    if quoted:  # «Artista「Canción」…»: el primer par tras un nombre es la canción
        name = clean_title(quoted.group(1)).strip(" -–—:|/")
        song = quoted.group(2).strip()
        if song:
            return _text(name or artist), _text(song)
    song = clean_title(title)
    if not _is_topic(channel):
        split = _split_dash(song)
        if split:
            return _text(split[0]), _text(split[1])
        if ": " in song:  # «Artista: Canción» solo si lo de antes es el canal
            left, right = (part.strip() for part in song.split(": ", 1))
            if left and right and _key(left) == _key(artist):
                return _text(artist), _text(right)
    return _text(artist), _text(song)


def _key(text: str) -> str:
    return re.sub(r"[\W_]+", "", naming.fold(text))


def _core(song: str) -> str:
    return _FEAT.sub("", song)


def pair_key(artist: str, song: str) -> str:
    a, s = _key(artist), _key(_core(song))
    return f"{a}|{s}" if a and s else ""


def artist_keys(artist: str) -> set[str]:
    """El artista entero y cada nombre suelto de un crédito múltiple."""
    keys = {_key(artist)}
    parts = [part for part in _CREDITS.split(artist) if part.strip()]
    if len(parts) > 1:
        keys.update(_key(part) for part in parts)
    keys.discard("")
    return keys


def local_keys(stem: str) -> tuple[Optional[str], set[str]]:
    """``(id de video, claves artista|título)`` de un nombre de archivo local."""
    found = _LOCAL_ID.search(stem)
    video_id = found.group(1) if found else None
    text = _TRACK_NUMBER.sub("", _LOCAL_ID.sub(" ", stem))
    text = clean_title(text)
    parts = text.split(" - ")
    keys: set[str] = set()
    for index in range(1, len(parts)):
        key = pair_key(" - ".join(parts[:index]).strip(), " - ".join(parts[index:]).strip())
        if key:
            keys.add(key)
    return video_id, keys


def track_keys(track: dict) -> set[str]:
    """Todas las claves artista|título con las que una pista de la biblioteca puede reconocerse."""
    keys: set[str] = set()
    title = str(track.get("title") or "")
    artist = _text(track.get("artist"))
    channel = str(track.get("channel") or "")
    for owner in (artist, channel):
        if owner:
            keys.add(pair_key(*parse_song(title, owner)))
            keys.add(pair_key(clean_channel(owner), clean_title(title)))
    meta = track.get("source_meta")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = None
    if isinstance(meta, dict):
        keys.add(pair_key(_text(meta.get("artist")), _text(meta.get("track"))))
    keys.discard("")
    return keys


# ---------------------------------------------------------------------------
# Semillas
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Seed:
    video_id: str
    track_id: str
    title: str
    artist: str


def _seed_of(track: dict) -> Optional[Seed]:
    source_id = track.get("source_id")
    if track.get("extractor") != "youtube" or not isinstance(source_id, str) or not _VIDEO_ID.fullmatch(source_id):
        return None
    artist, song = parse_song(str(track.get("title") or ""), _text(track.get("artist")) or str(track.get("channel") or ""))
    return Seed(source_id, str(track["id"]), song or _text(track.get("title")), artist)


def pick_seeds(tracks: Iterable[dict], limit: int = MAX_SEEDS) -> list[Seed]:
    """Hasta ``limit`` semillas variadas: una por artista y, si sobra sitio, más de los que más tienen."""
    groups: dict[str, list[Seed]] = {}
    seen: set[str] = set()
    for track in tracks:  # de la más nueva a la más vieja
        seed = _seed_of(track)
        if seed is None or seed.video_id in seen:
            continue
        seen.add(seed.video_id)
        owner = _key(seed.artist) or f"#{seed.track_id}"
        groups.setdefault(owner, []).append(seed)
    ordered = sorted(groups.values(), key=lambda group: -len(group))  # estable: a igual cantidad, la más nueva
    picked: list[Seed] = []
    for level in range(max((len(g) for g in ordered), default=0)):
        for group in ordered:
            if level < len(group) and len(picked) < limit:
                picked.append(group[level])
    return picked


def resolve(db: Database, scope: str, ident: Optional[str]) -> tuple[str, list[Seed]]:
    """``(clave de caché, semillas)`` de un ámbito; 404 si no existe, 422 si no hay semillas."""
    if scope == "track":
        track_id = safety.validate_track_id(ident or "")
        tracks = db.recommend_tracks([track_id])
        if not tracks:
            raise safety.not_found("La pista no existe.")
        key = f"track:{track_id}"
    elif scope == "job":
        if not isinstance(ident, str) or db.get_job(ident) is None:
            raise safety.not_found("El trabajo no existe.")
        tracks = db.recommend_tracks(db.job_track_ids(ident))
        key = f"job:{ident}"
    elif scope == "library":
        tracks, key = db.recommend_tracks(), "library"
    else:
        raise safety.bad_request("invalid_request", "El ámbito no es válido.")
    seeds = pick_seeds(tracks)
    if not seeds:
        raise ApiError(
            422, "no_seeds",
            "No hay ninguna canción de YouTube desde la que buscar música parecida. "
            "Las recomendaciones salen del Mix de YouTube y necesitan una pista descargada de allí.",
        )
    return key, seeds


# ---------------------------------------------------------------------------
# Puntaje
# ---------------------------------------------------------------------------

@dataclass
class _Candidate:
    video_id: str
    title: str
    artist: str
    duration: int
    score: float = 0.0
    first: int = MIX_SIZE
    best: float = 0.0
    seed: int = 0


def _usable(entry: Any) -> Optional[tuple[str, str, str, int]]:
    """``(id, artista, título, segundos)`` de una entrada que vale la pena mostrar."""
    if not isinstance(entry, dict):
        return None
    video_id = entry.get("id")
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        return None
    title = _text(entry.get("title"), 300)
    if not title or title.lower() in _REMOVED:
        return None
    if str(entry.get("availability") or "").lower() in _BAD_AVAILABILITY:
        return None
    if str(entry.get("live_status") or "").lower() in _LIVE:
        return None
    duration = entry.get("duration")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration != duration:
        return None
    if not MIN_DURATION <= duration <= MAX_DURATION:
        return None
    artist, song = parse_song(title, str(entry.get("channel") or ""))
    if not artist or not song:
        return None
    return video_id, artist, song, int(duration)


def _weight(position: int) -> float:
    """Una semilla cuenta 1; estar arriba en su Mix suma hasta 0,5 más (la cantidad manda)."""
    return 1.0 + 0.5 * (1.0 - min(position, MIX_SIZE) / MIX_SIZE)


def add_mix(found: dict[str, _Candidate], seed_index: int, entries: Any) -> None:
    if not isinstance(entries, (list, tuple)):
        return
    seen: set[str] = set()
    for position, entry in enumerate(entries[:MIX_SIZE]):
        parsed = _usable(entry)
        if parsed is None or parsed[0] in seen:
            continue
        video_id, artist, song, duration = parsed
        seen.add(video_id)
        candidate = found.setdefault(video_id, _Candidate(video_id, song, artist, duration))
        weight = _weight(position)
        candidate.score += weight
        candidate.first = min(candidate.first, position)
        if weight > candidate.best:
            candidate.best, candidate.seed = weight, seed_index


@dataclass
class Exclusions:
    ids: set[str]
    keys: set[str]


def build_exclusions(seeds: list[Seed], library: list[dict], local_stems: Iterable[str]) -> Exclusions:
    ids = {seed.video_id for seed in seeds}
    keys: set[str] = {pair_key(seed.artist, seed.title) for seed in seeds}
    for track in library:
        if track.get("extractor") == "youtube" and isinstance(track.get("source_id"), str):
            ids.add(track["source_id"])
        keys |= track_keys(track)
    for stem in local_stems:
        video_id, found = local_keys(stem)
        if video_id:
            ids.add(video_id)
        keys |= found
    keys.discard("")
    return Exclusions(ids, keys)


def rank(found: dict[str, _Candidate], seeds: list[Seed], excluded: Exclusions) -> list[dict]:
    """Los mejores: sin lo excluido, sin repetidos, máx. 2 por artista y 30 en total."""
    items: list[dict] = []
    titles: set[str] = set()
    per_artist: dict[str, int] = {}
    for cand in sorted(found.values(), key=lambda c: (-c.score, c.first, c.video_id)):
        if len(items) >= MAX_RESULTS:
            break
        key = pair_key(cand.artist, cand.title)
        if cand.video_id in excluded.ids or (key and (key in excluded.keys or key in titles)):
            continue
        owners = artist_keys(cand.artist)
        if any(per_artist.get(owner, 0) >= MAX_PER_ARTIST for owner in owners):
            continue
        for owner in owners:
            per_artist[owner] = per_artist.get(owner, 0) + 1
        if key:
            titles.add(key)
        seed = seeds[cand.seed]
        label = _text(seed.title, 80)
        reason = f"Parecida a «{label}»" + (f" de {_text(seed.artist, 60)}" if seed.artist else "")
        items.append({
            "kind": "track",
            "title": _text(cand.title),
            "artist": _text(cand.artist),
            "reason": reason,
            "seed": {"title": label, "artist": _text(seed.artist, 60)},
            "score": round(cand.score, 3),
            "youtube_url": youtube_url(cand.video_id),
            "duration": cand.duration,
        })
    return items


# ---------------------------------------------------------------------------
# La tanda en segundo plano
# ---------------------------------------------------------------------------

def _idle() -> dict:
    return {"operation_id": None, "scope": None, "id": None, "status": "idle", "done": 0, "total": 0,
            "progress": 0.0, "message": None, "items": [], "created_at": None}


def _fresh(created_at: str) -> bool:
    try:
        made = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if made.tzinfo is None:
        made = made.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - made < timedelta(hours=CACHE_HOURS)


class _Cancelled(Exception):
    """La lectura se abandonó porque se canceló o se cerró."""


class Recommender:
    """Una tanda a la vez, con pausa entre lecturas y cancelable."""

    def __init__(self, db: Database, bus: "EventBus", local: "LocalLibrary", reader: MixReader,
                 pause: Optional[float] = None) -> None:
        self._db = db
        self._bus = bus
        self._local = local
        self._reader = reader
        self.pause = PAUSE if pause is None else pause
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state = _idle()

    # -- estado -----------------------------------------------------------
    def _cached(self, key: str) -> Optional[dict]:
        stored = self._db.get_recommendation(key)
        if stored is None or not _fresh(stored[1]):
            return None
        payload, created_at = stored
        scope, _, ident = key.partition(":")
        items = self._still_new(payload.get("items"))
        return {**_idle(), "scope": scope, "id": ident or None, "status": str(payload.get("status") or "done"),
                "progress": 1.0, "message": payload.get("message"),
                "items": items if isinstance(items, list) else [], "created_at": created_at}

    def _still_new(self, items: Any) -> list:
        """Lo guardado sin lo que ya se descargó o se añadió a la música local después."""
        if not isinstance(items, list) or not items:
            return []
        excluded = self._exclusions([])
        kept = []
        for item in items:
            if not isinstance(item, dict):
                continue
            video_id = str(item.get("youtube_url") or "").rpartition("v=")[2]
            key = pair_key(str(item.get("artist") or ""), str(item.get("title") or ""))
            if video_id in excluded.ids or (key and key in excluded.keys):
                continue
            kept.append(item)
        return kept

    def _exclusions(self, seeds: list[Seed]) -> Exclusions:
        try:
            stems = [PurePosixPath(str(f["name"])).stem for f in self._local.scan().get("files", [])]
        except OSError:
            stems = []
        return build_exclusions(seeds, self._db.recommend_tracks(), stems)

    def state(self, scope: Optional[str] = None, ident: Optional[str] = None) -> dict:
        """El estado de la tanda del ámbito pedido; si no corre, lo último guardado (24 h)."""
        with self._lock:
            current = dict(self._state)
        if scope is None or (current["scope"] == scope and current["id"] == ident
                             and current["status"] != "idle"):
            if current["status"] != "running":
                current["items"] = self._still_new(current["items"])
            return current
        if scope != "library" and not ident:
            return _idle()
        key = scope if scope == "library" else f"{scope}:{ident}"
        return self._cached(key) or _idle()

    def cached_done(self, scope: str, ident: Optional[str]) -> Optional[dict]:
        key = "library" if scope == "library" else f"{scope}:{ident}"
        found = self._cached(key)
        return found if found and found["status"] == "done" else None

    def _update(self, **values: Any) -> None:
        with self._lock:
            self._state.update(values)
            total = self._state["total"]
            self._state["progress"] = self._state["done"] / total if total else 1.0
            state = dict(self._state)
        self._bus.publish("recommend", state)

    # -- control ----------------------------------------------------------
    def start(self, scope: str, ident: Optional[str], key: str, seeds: list[Seed]) -> dict:
        with self._lock:
            if self._state["status"] == "running":
                raise ApiError(409, "conflict", "Ya hay una búsqueda de música parecida en marcha.")
            self._cancel = threading.Event()
            self._state = {**_idle(), "operation_id": uuid.uuid4().hex, "scope": scope, "id": ident,
                           "status": "running", "total": len(seeds)}
            self._thread = threading.Thread(
                target=self._run, args=(key, seeds, self._cancel), name="musica-recommend", daemon=True
            )
            state = dict(self._state)
        self._thread.start()
        return state

    def cancel(self) -> dict:
        with self._lock:
            if self._state["status"] == "running":
                self._cancel.set()
            return dict(self._state)

    def close(self) -> None:
        self._cancel.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)

    # -- trabajo ----------------------------------------------------------
    def _run(self, key: str, seeds: list[Seed], cancel: threading.Event) -> None:
        status, message, failed, streak, read = "done", None, 0, 0, 0
        found: dict[str, _Candidate] = {}
        items: list[dict] = []
        try:
            for index, seed in enumerate(seeds):
                if cancel.is_set():
                    status = "cancelled"
                    break
                if index and cancel.wait(self.pause):
                    status = "cancelled"
                    break
                try:
                    entries = self._read(seed.video_id, cancel)
                except _Cancelled:
                    status = "cancelled"
                    break
                except identify.RateLimited as exc:
                    status = "limited"
                    message = str(exc) or "YouTube está limitando las lecturas."
                    break
                except Exception as exc:  # yt-dlp lanza de todo: se cuenta y se sigue
                    logger.warning("Lectura del Mix fallida: %s", safety.shorten_for_error(exc))
                    failed, streak = failed + 1, streak + 1
                    if streak >= MAX_FAILURES:
                        status = "failed"
                        message = f"No se pudo leer el Mix de YouTube: {safety.shorten_for_error(exc)}"
                        break
                else:
                    streak, read = 0, read + 1
                    add_mix(found, index, entries)
                self._update(done=index + 1)
            if status != "cancelled":
                items = self._finish(seeds, found)
                if status == "done":
                    if failed:
                        message = f"{failed} de {len(seeds)} lecturas fallaron; el resultado puede estar incompleto."
                    elif not items:
                        message = "YouTube no devolvió música parecida que no tengas ya."
                created = utc_now()
                if read or items:
                    self._db.save_recommendation(key, {"status": status, "message": message, "items": items}, created)
                done = {"done": len(seeds)} if status == "done" else {}
                self._update(status=status, message=message, items=items, created_at=created, **done)
                return
        except Exception as exc:  # el hilo nunca debe dejar el estado en "running"
            logger.exception("Falló la búsqueda de música parecida")
            status, message = "failed", safety.shorten_for_error(exc)
        self._update(status=status, message=message, items=[])

    def _read(self, video_id: str, cancel: threading.Event) -> Any:
        """La lectura corre en un hilo daemon y se espera por tramos cortos atendiendo la cancelación."""
        box: dict[str, Any] = {}
        done = threading.Event()

        def work() -> None:
            try:
                box["value"] = self._reader(video_id)
            except BaseException as exc:  # se reenvía al hilo de la tanda
                box["error"] = exc
            finally:
                done.set()

        threading.Thread(target=work, name="musica-recommend-read", daemon=True).start()
        while not done.wait(0.1):
            if cancel.is_set():
                raise _Cancelled()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def _finish(self, seeds: list[Seed], found: dict[str, _Candidate]) -> list[dict]:
        if not found:
            return []
        return rank(found, seeds, self._exclusions(seeds))

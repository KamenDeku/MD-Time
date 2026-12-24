"""Identificar el origen de un archivo con los resultados de una búsqueda en YouTube.

Solo sale a la red el nombre limpio del archivo (``clean_query``), nunca rutas, y no
se descarga nada. Los resultados se guardan en SQLite, así una búsqueda no se repite
y la deducción puede mejorar sin volver a preguntar. Lo deducido es siempre una
sugerencia: el usuario decide.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Callable, Optional

from . import naming, safety
from .db import Database

if TYPE_CHECKING:  # solo la anotación: jobs importa flac, que importa este módulo
    from .jobs import EventBus

RESULTS = 6  # resultados que se piden por archivo
PAUSE = 2.0  # segundos entre búsquedas reales
MAX_QUERY = 100
MAX_FAILURES = 3  # búsquedas seguidas fallidas antes de parar

logger = logging.getLogger("musica.identify")

Search = Callable[[str], list[dict]]  # [{"title", "channel", "url"}]


class RateLimited(Exception):
    """YouTube está limitando las peticiones: hay que parar."""


# ---------------------------------------------------------------------------
# La consulta
# ---------------------------------------------------------------------------

# Palabras que no identifican una canción: ni cuentan para el parecido ni son un origen.
_NOISE = frozenset(
    "a an the of and or in on to for from with by vs no de la el op ed ost opening ending theme "
    "openings endings themes song songs music video audio full official lyrics lyric cover version "
    "ver size tv anime game original soundtrack insert main intro outro amv mv hd hq 4k mp3 remix "
    "instrumental karaoke nightcore extended hour hours loop best top all collection compilation "
    "playlist mix new japanese english spanish latino sub subbed dub season part episode character "
    "feat ft topic records channel battle boss".split()
)
_MARKS = r"(?:op|ed)\s*\d*|opening|ending|ost"
_QUERY_MARK = re.compile(rf"(?<![a-z])(?:{_MARKS})(?![a-z])|オープニング|エンディング|主題歌")
_WORDS = re.compile(r"[a-z0-9à-öø-ÿāēīōū]+|[ぁ-ヿ㐀-鿿가-힯]+")


def clean_query(stem: str) -> str:
    """El nombre del archivo sin lo que solo estorba; ``""`` si no sirve para buscar."""
    text = naming._COPY.sub("", stem)
    text = naming._GLUED_EXT.sub("", text)
    text = re.sub(r"\[[A-Za-z0-9_-]{11}\]", " ", text)  # id de video que deja yt-dlp
    text = re.sub(r"(?:https?://|www\.)\S+", " ", text)
    text = re.sub(r"^\s*\d{1,3}\s*(?:[.)]|\s-)\s+", "", text)  # número de pista
    text = re.sub(r"[_\x00-\x1f\x7f]+", " ", text)
    text = " ".join(text.split())[:MAX_QUERY].strip(" -–—|.")
    return text if _tokens(text) else ""


def _plain(text: str) -> str:
    return re.sub(r"[’']s?(?![a-z])", "", naming.fold(text))


def _tokens(text: str) -> list[str]:
    return [
        word for word in _WORDS.findall(_plain(text))
        if len(word) > 1 and word not in _NOISE and not word.isdigit()
        and not re.fullmatch(r"(?:op|ed)\d+", word)
    ]


def _resembles(query: str, result: dict) -> bool:
    """El resultado tiene que hablar del mismo archivo: 2 de cada 3 palabras."""
    wanted = set(_tokens(query))
    text = _plain(f"{result['title']} {result.get('channel') or ''}")
    words = set(_WORDS.findall(text))
    glued = "".join(words)
    found = sum(w in words or (not w.isascii() and w in text) or (len(w) > 5 and w in glued) for w in wanted)
    return bool(wanted) and found * 3 >= len(wanted) * 2


# ---------------------------------------------------------------------------
# La deducción
# ---------------------------------------------------------------------------

_OPEN, _CLOSE = "「『\"“《", "」』\"”》"
_QUOTED = rf"[{_OPEN}]([^{_OPEN}{_CLOSE}]{{2,60}})[{_CLOSE}]"
# Señal fuerte: el propio título dice de dónde sale.
_FROM = (
    re.compile(rf"(?<![a-z])from\s+(?:the\s+)?(?:(?:tv\s+)?(?:anime|game|series|movie)\s+)?{_QUOTED}", re.IGNORECASE),
    re.compile(r"[(\[（【]\s*from\s+(?:the\s+)?([^()\[\]（）【】]{2,60}?)\s*[)\]）】]", re.IGNORECASE),
    re.compile(rf"(?:アニメ|ゲーム|映画|ドラマ)\s*{_QUOTED}"),
)
_KEYWORD = re.compile(
    rf"(?<![a-z])(?:(?:full\s+)?(?:{_MARKS})|(?:main\s+)?theme(?:\s+song)?|original\s+soundtrack)(?![a-z])"
    r"|オープニング|エンディング|主題歌",
    re.IGNORECASE,
)
_SPLIT = re.compile(r"\s+[-–—~〜:]\s+|\s*[|｜/／【】\[\]()（）]\s*|:\s+")
_QUOTED_BEFORE = re.compile(_QUOTED + r"\s*(?:(?:tv\s+)?(?:anime|アニメ)\s*)?$", re.IGNORECASE)
_LEAD = re.compile(r"^(?:(?:the|tv|anime|game)\s+|(?:tv)?アニメ\s*)+", re.IGNORECASE)
_TAIL = re.compile(
    r"(?:\s+(?:(?:season|part|cour)\s*\d+|\d+(?:st|nd|rd|th)\s+season|anime|tv|creditless|full|official|"
    r"の|第\d+期)|\s*第\d+期)+$",
    re.IGNORECASE,
)


@dataclass
class Guess:
    origin: str
    url: Optional[str]
    votes: int


def _candidate(text: str) -> str:
    text = " ".join(text.split()).strip(" -–—~〜|:・,.!\"'「」『』“”")
    previous = None
    while text != previous:
        previous = text
        text = _TAIL.sub("", _LEAD.sub("", text)).strip(" -–—~〜|:・,.")
    words = _WORDS.findall(_plain(text))
    if not (2 <= len(text) <= 60 and len(words) <= 7):
        return ""
    if not _tokens(text) or naming.is_generic(text) or text[0].isdigit():
        return ""
    return text


def _patterns(title: str) -> list[tuple[str, bool, str]]:
    """``(candidato, señal fuerte, palabra clave)`` que se leen en un título."""
    found = [(m.group(1), True, "from") for pattern in _FROM for m in pattern.finditer(title)]
    for match in _KEYWORD.finditer(title):
        word = match.group().casefold()
        before = title[: match.start()].rstrip()
        quoted = _QUOTED_BEFORE.search(before)
        if quoted:
            found.append((quoted.group(1), False, word))
            continue
        segments = _SPLIT.split(before)
        text = segments[-1] if segments else ""
        if not _candidate(text):  # "X - Opening": el nombre quedó en el tramo anterior
            rest = [s for s in segments[:-1] if s.strip()]
            if text.strip() or not rest:
                continue
            text = rest[-1]
        found.append((text, False, word))
    return found


def _canonical(engine: naming.Engine, text: str) -> str:
    """El nombre como lo escribe el motor, si ya conoce ese origen."""
    known = engine.parse_origin(text)
    if known:
        return known[0]
    found = engine.detect(naming.Signals(title=text))
    return found[0] if found else text


def _origins(engine: naming.Engine, query: str, result: dict) -> dict[str, tuple[str, bool]]:
    """``{clave: (escritura, fuerte)}`` de un resultado: un voto por origen."""
    title = str(result.get("title") or "")[: naming.MAX_SIGNAL]
    channel = str(result.get("channel") or "")
    channel = re.sub(r"\s*-\s*Topic$", "", channel)
    wanted = set(_tokens(query))
    marked = bool(_QUERY_MARK.search(naming.fold(query)))
    found: dict[str, tuple[str, bool]] = {}

    def add(origin: str, strong: bool) -> None:
        origin = safety.sanitize_file_name(origin)
        key = naming.key_of(_plain(origin))
        if key:
            found[key] = (origin, strong or found.get(key, ("", False))[1])

    known = engine.detect(naming.Signals(title=title, channel=channel))
    if known:
        add(known[0], False)
    for raw, strong, word in _patterns(title):
        text = _candidate(raw)
        if not text:
            continue
        origin = _canonical(engine, text)
        if origin == text:  # desconocido: más filtros
            tokens = set(_tokens(text))
            if naming.key_of(text) == naming.key_of(channel) and not strong:
                continue  # "Grupo - Theme": el canal es el artista
            if tokens <= wanted:
                # Es parte del nombre buscado: solo vale en "X OP 2", no en "Junko's Theme".
                if not (marked and ("theme" not in word) and not re.search(r"[’']s$", text)):
                    continue
        add(origin, strong)
    return found


def deduce(engine: naming.Engine, query: str, results: list[dict]) -> Optional[Guess]:
    """El origen en el que coinciden los resultados, o ``None``.

    Hace falta que lo digan dos resultados distintos, o uno con "(From X)". Un
    empate no se adivina.
    """
    votes: Counter = Counter()
    spellings: dict[str, Counter] = {}
    strong: set[str] = set()
    links: dict[str, Optional[str]] = {}
    for result in results:
        if not _resembles(query, result):
            continue
        for key, (origin, sure) in _origins(engine, query, result).items():
            votes[key] += 1
            spellings.setdefault(key, Counter())[origin] += 1
            if sure:
                strong.add(key)
            if not links.get(key):
                links[key] = _public_url(result.get("url"))
    ranked = sorted(
        (key for key in votes if votes[key] > 1 or key in strong),
        key=lambda k: (-votes[k], k not in strong, k),
    )
    if not ranked:
        return None
    best = ranked[0]
    if len(ranked) > 1:
        other = ranked[1]
        if (votes[other], other in strong) == (votes[best], best in strong):
            return None
    spelled = spellings[best]
    origin = min(spelled, key=lambda s: (-spelled[s], s.isupper() or s.islower(), s))
    return Guess(origin, links.get(best), votes[best])


_memo: dict[tuple[str, str, str], Optional[Guess]] = {}


def _remembered(engine: naming.Engine, query: str, results: list[dict]) -> Optional[Guess]:
    """``deduce`` sin repetir el trabajo en cada análisis (~10 ms por archivo)."""
    key = (engine.rules.model_dump_json(), query, json.dumps(results))
    if key not in _memo:
        if len(_memo) >= 5000:
            _memo.clear()
        _memo[key] = deduce(engine, query, results)
    return _memo[key]


def _public_url(value: object) -> Optional[str]:
    """Solo http(s) a un host público llega a la pantalla."""
    try:
        return safety.validate_url(value) if isinstance(value, str) else None
    except safety.ApiError:
        return None


# ---------------------------------------------------------------------------
# La sugerencia sobre una propuesta del análisis
# ---------------------------------------------------------------------------

def overlay(
    engine: naming.Engine, db: Database, stem: str, proposal: naming.Proposal, forced: bool
) -> tuple[naming.Proposal, Optional[str], bool]:
    """``(propuesta, enlace, ya buscado)`` con lo guardado; no usa la red.

    Solo cambia lo que está "por revisar", o lo que el usuario mandó identificar.
    """
    query = clean_query(stem)
    results = db.get_search(naming.fold(query)) if query else None
    if results is None or not (forced or proposal.status == naming.REVIEW):
        return proposal, None, results is not None
    guess = _remembered(engine, query, results)
    suggested = engine.suggest(stem, guess.origin) if guess else None
    if guess is None or suggested == stem:
        if proposal.status == naming.REVIEW:
            proposal.reason = "YouTube: sin sugerencia"
        return proposal, None, True
    count = f"{guess.votes} resultados" if guess.votes > 1 else "1 resultado"
    return (
        naming.Proposal(suggested, guess.origin, naming.PROBABLE, True, f"YouTube: {count}"),
        guess.url,
        True,
    )


def stem_of(rel: str) -> str:
    return PurePosixPath(rel).stem


# ---------------------------------------------------------------------------
# El trabajo en segundo plano
# ---------------------------------------------------------------------------

_IDLE = {"operation_id": None, "status": "idle", "done": 0, "total": 0,
         "found": 0, "progress": 0.0, "message": None}


class Identifier:
    """Una tanda de búsquedas a la vez, con pausa entre ellas y cancelable."""

    def __init__(self, db: Database, bus: EventBus, search: Search, engine: Callable[[], naming.Engine],
                 pause: float = PAUSE) -> None:
        self._db = db
        self._bus = bus
        self._search = search
        self._engine = engine
        self.pause = pause
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._kind = "identify"  # quién pidió la tanda; es también el nombre del evento SSE
        self._state = dict(_IDLE)

    def state(self, kind: str = "identify") -> dict:
        with self._lock:
            return dict(self._state if kind == self._kind else _IDLE)

    def _update(self, **values) -> None:
        with self._lock:
            self._state.update(values)
            total = self._state["total"]
            self._state["progress"] = self._state["done"] / total if total else 1.0
            state = dict(self._state)
        self._bus.publish(self._kind, state)

    def start(self, stems: list[str], kind: str = "identify") -> dict:
        with self._lock:
            if self._state["status"] == "running":
                raise safety.ApiError(409, "conflict", "Ya hay una búsqueda en YouTube en marcha.")
            self._kind = kind
            self._cancel = threading.Event()
            self._state.update(operation_id=uuid.uuid4().hex, status="running", done=0,
                               total=len(stems), found=0, progress=0.0, message=None)
            self._thread = threading.Thread(
                target=self._run, args=(stems, self._cancel), name="musica-identify", daemon=True
            )
        self._thread.start()
        return self.state(kind)

    def cancel(self, kind: str = "identify") -> dict:
        with self._lock:
            if kind == self._kind:
                self._cancel.set()
        return self.state(kind)

    def close(self) -> None:
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self, stems: list[str], cancel: threading.Event) -> None:
        status, message, found, failed, streak, searched = "done", None, 0, 0, 0, False
        try:
            engine = self._engine()
            for done, stem in enumerate(stems, start=1):
                if cancel.is_set():
                    status = "cancelled"
                    break
                query = clean_query(stem)
                results = self._db.get_search(naming.fold(query)) if query else []
                if results is None:
                    if searched and cancel.wait(self.pause):
                        status = "cancelled"
                        break
                    searched = True
                    try:
                        results = self._search(query)
                    except RateLimited:
                        status = "limited"
                        message = ("YouTube está limitando las búsquedas. Lo ya buscado se conserva; "
                                   "vuelve a intentarlo más tarde.")
                        break
                    except Exception as exc:  # yt-dlp lanza de todo: se cuenta y se sigue
                        logger.warning("Búsqueda fallida: %s", safety.shorten_for_error(exc))
                        failed, streak = failed + 1, streak + 1
                        if streak >= MAX_FAILURES:
                            status = "failed"
                            message = f"No se pudo buscar en YouTube: {safety.shorten_for_error(exc)}"
                            break
                        results = None
                    else:
                        streak = 0
                        self._db.save_search(naming.fold(query), results)
                if results and deduce(engine, query, results):
                    found += 1
                self._update(done=done, found=found)
            if status == "done" and failed:
                message = f"{failed} búsquedas fallaron; puedes repetirlas."
        except Exception as exc:  # el hilo nunca debe dejar el estado en "running"
            logger.exception("Falló la identificación")
            status, message = "failed", safety.shorten_for_error(exc)
        self._update(status=status, found=found, message=message)

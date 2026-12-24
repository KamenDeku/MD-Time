"""Motor de nombres por reglas (formato "{titulo} - {origen}" o el del usuario). Sin IA.

``Engine.propose`` es puro (no toca el disco). ``load_rules``/``save_rules`` leen y
escriben ``reglas.json``; si el archivo está mal se usan las reglas de fábrica y
no se sobrescribe.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Annotated, Iterable, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import catalog, safety

SURE, PROBABLE, REVIEW = "segura", "probable", "revisar"
RULES_FILE = "reglas.json"
MAX_RULES_BYTES = 512 * 1024
MAX_SIGNAL = 5000  # caracteres de cada señal que se miran

# ---------------------------------------------------------------------------
# Formato de nombres
# ---------------------------------------------------------------------------

DEFAULT_FORMAT = "{titulo} - {origen}"
MAX_FORMAT = 120
VARIABLES = ("titulo", "origen", "canal", "artista", "playlist", "n")
_VAR = re.compile(r"\{(" + "|".join(VARIABLES) + r")\}")
_PAIRS = {"(": ")", "[": "]", "【": "】", "（": "）", "「": "」", "『": "』"}
# Lo que une un tramo con otro: si un tramo se queda sin datos, se va con su separador.
_PART = re.compile(
    r"(\s+(?:[-–—~·•+=&]+|x|feat\.?|ft\.|by)\s+|\s*[,;、]\s*|\s+[-–—~·•+=&]+|[-–—~·•+=&]+\s+"
    r"|(?<![^\W_])[-–—_]+|[-–—_]+(?![^\W_]))"
)
_AFTER_VAR = re.compile(r"[.)]\s+")  # "{n}. {titulo}"
# Lo que marca dónde acaba {origen}: un signo con espacio, un paréntesis, "_", "," o ";".
# Con menos ("KR Den-O" tiene espacio y guion) hay que buscar un origen conocido en el nombre.
_LIMIT = re.compile(r"[()\[\]【】（）「」『』_,;、]|\s[^\w\s]|[^\w\s]\s")


def format_error(formato: str) -> Optional[str]:
    """Por qué no sirve el formato, o ``None``."""
    if len(formato) > MAX_FORMAT:
        return f"El formato admite como máximo {MAX_FORMAT} caracteres."
    for name in re.findall(r"\{([^{}]*)\}", formato):
        if name not in VARIABLES:
            return f"Variable desconocida: {{{name}}}."
    literal = _VAR.sub("", formato)
    if "{" in literal or "}" in literal:
        return "Hay una llave { o } suelta."
    if "{titulo}" not in formato:
        return "El formato necesita {titulo}."
    if any(c in '<>:"/\\|?*' or unicodedata.category(c).startswith("C") for c in literal):
        return 'Fuera de las variables no se admiten < > : " / \\ | ? * ni caracteres invisibles.'
    if formato.strip().startswith(".") or formato.strip().endswith("."):
        return "El formato no puede empezar ni terminar con un punto."
    return None


@lru_cache(maxsize=64)
def _tree(formato: str) -> tuple:
    """Nodos ``("lit", texto)``, ``("var", nombre)`` y ``("group", abre, hijos, cierra)``."""
    stack: list[tuple[str, list]] = [("", [])]
    for token in re.split(r"(\{\w+\}|[()\[\]【】（）「」『』])", formato):
        if token in _PAIRS:
            stack.append((token, []))
        elif len(stack) > 1 and token == _PAIRS[stack[-1][0]]:
            opening, children = stack.pop()
            stack[-1][1].append(("group", opening, tuple(children), token))
        elif _VAR.fullmatch(token):
            stack[-1][1].append(("var", token[1:-1]))
        elif token:
            stack[-1][1].append(("lit", token))
    while len(stack) > 1:  # un paréntesis sin pareja es texto normal
        opening, children = stack.pop()
        stack[-1][1].extend([("lit", opening), *children])
    return tuple(stack[0][1])


def _names(nodes: Iterable[tuple]) -> set[str]:
    found: set[str] = set()
    for node in nodes:
        if node[0] == "var":
            found.add(node[1])
        elif node[0] == "group":
            found |= _names(node[2])
    return found


def _render(nodes: tuple, values: dict[str, str]) -> str:
    segments: list[tuple[str, list]] = [("", [])]  # (separador que lo precede, nodos)
    after_var = False
    for node in nodes:
        if node[0] != "lit":
            segments[-1][1].append(node)
            after_var = node[0] == "var"
            continue
        text = node[1]
        if after_var and (mark := _AFTER_VAR.match(text)):
            segments.append((mark.group(), []))
            text = text[mark.end():]
        after_var = False
        for i, piece in enumerate(_PART.split(text)):
            if i % 2:
                segments.append((piece, []))
            elif piece:
                segments[-1][1].append(("lit", piece))

    out = ""
    for separator, content in segments:
        names = _names(content)
        if names and not any(values.get(name) for name in names):
            continue
        text, space = "", False
        for node in content:
            if node[0] == "lit":
                pieces = re.split(r"(\s+)", node[1])
            elif node[0] == "var":
                pieces = [values.get(node[1], "")]
            else:
                inner = _names(node[2])
                empty = inner and not any(values.get(name) for name in inner)
                pieces = [] if empty else [node[1] + _render(node[2], values) + node[3]]
            for piece in pieces:
                if node[0] == "lit" and piece.isspace():
                    space = True
                elif piece:
                    text += (" " if space and text else "") + piece
                    space = False
        if text:
            out += (separator if out else "") + text
    return out


def _weak_origin(formato: str) -> bool:
    """``True`` si el separador no basta para saber dónde acaba ``{origen}``."""
    parts = _VAR.split(formato)  # texto, variable, texto, …
    return any(
        "origen" in (parts[i], parts[i + 2])
        and "n" not in (parts[i], parts[i + 2])
        and not _LIMIT.search(parts[i + 1])
        for i in range(1, len(parts) - 2, 2)
    )


# Un guion o barra colgando en un valor: se ha partido mal un nombre con otro separador.
_DANGLING = re.compile(r"^[-–—|]+(?:\s|$)|\s[-–—|]+$")


def format_name(formato: str, values: dict[str, str]) -> str:
    """El nombre según el formato. Lo vacío se va junto con su separador o sus paréntesis."""
    return _render(_tree(formato), {k: _portable(v) for k, v in values.items()})


@lru_cache(maxsize=256)
def _reader(formato: str, dropped: tuple[str, ...], lazy: bool, origin: str = "") -> re.Pattern:
    """El formato al revés, suponiendo vacías las variables de ``dropped``.

    Con ``origin``, ``{origen}`` solo puede ser ese texto.
    """
    marks = {name: "" if name in dropped else f"\x00{name}\x00" for name in VARIABLES}
    parts = _render(_tree(formato), marks).split("\x00")
    pattern, seen = "", set()
    for i, part in enumerate(parts):
        if not i % 2:
            pattern += re.escape(part)
        elif part in seen:
            pattern += f"(?P={part})"
        else:
            seen.add(part)
            body = r"\d{2,3}" if part == "n" else ".+" if part == "titulo" and not lazy else ".+?"
            if part == "origen" and origin:
                body = re.escape(origin)
            pattern += f"(?P<{part}>{body})"
    return re.compile(pattern, re.DOTALL)


_EXAMPLES = (
    ("Con origen", {"titulo": "Excite", "origen": "KR Ex-Aid", "canal": "Avex", "artista": "Daichi Miura",
                    "playlist": "Openings"}),
    ("Sin canal", {"titulo": "Ahoy!!", "origen": "Marine Hololive", "artista": "Marine",
                   "playlist": "Favoritas"}),
    ("Con número", {"titulo": "Be The One", "origen": "KR Build", "canal": "Toei", "artista": "PANDORA",
                    "playlist": "Build", "n": "07"}),
)


def format_preview(formato: str) -> dict:
    formato = formato.strip()
    error = format_error(formato)
    examples = [] if error else [
        {"label": label, "name": format_name(formato, values)} for label, values in _EXAMPLES
    ]
    preview = {"error": error, "examples": examples}
    if not error and "" in _VAR.split(formato)[2:-1:2]:
        preview["warning"] = (
            "Sin nada entre dos variables, puede que un nombre ya ordenado no se lea bien."
        )
    return preview


# ---------------------------------------------------------------------------
# reglas.json
# ---------------------------------------------------------------------------

Name = Annotated[str, Field(min_length=1, max_length=80)]


class Entry(BaseModel):
    """Nombre nuevo, o más alias para uno de fábrica (si ``nombre`` coincide)."""

    model_config = ConfigDict(extra="forbid")

    nombre: Name
    alias: list[Name] = Field(default_factory=list, max_length=50)


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    limpiar_titulo: bool = False
    quitar_repetidos: bool = True
    canales: dict[
        Annotated[str, Field(min_length=1, max_length=safety.MAX_URL_LENGTH)], Name
    ] = Field(default_factory=dict, max_length=2000)
    riders: list[Entry] = Field(default_factory=list, max_length=300)
    sentai: list[Entry] = Field(default_factory=list, max_length=300)
    hololive: list[Entry] = Field(default_factory=list, max_length=500)
    origenes: list[Entry] = Field(default_factory=list, max_length=1000)
    formato: str = DEFAULT_FORMAT
    ignoradas: list[Name] = Field(default_factory=list, max_length=5000)  # sugerencias descartadas

    @field_validator("formato")
    @classmethod
    def _formato(cls, value: str) -> str:
        value = value.strip()
        error = format_error(value)
        if error:
            raise ValueError(error)
        return value


class RulesError(Exception):
    pass


def load_rules(data_dir: Path) -> tuple[Rules, Optional[str]]:
    """Reglas del usuario y, si ``reglas.json`` no sirve, un aviso."""
    path = Path(data_dir) / RULES_FILE
    if not os.path.lexists(path):
        return Rules(), None
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_RULES_BYTES:
            raise RulesError("no es un archivo normal de menos de 512 KB")
        return Rules.model_validate(json.loads(path.read_text(encoding="utf-8-sig"))), None
    except ValidationError as exc:
        first = exc.errors()[0]
        reason = f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
    except (OSError, ValueError, RulesError, RecursionError) as exc:
        reason = str(exc)
    return Rules(), (
        f"{RULES_FILE} tiene un error y se usan las reglas de fábrica. {reason}"[:300]
    )


def save_rules(data_dir: Path, rules: Rules) -> None:
    """Escritura atómica. No pisa un ``reglas.json`` con errores."""
    _, warning = load_rules(data_dir)
    if warning:
        raise RulesError(warning)
    try:
        Rules.model_validate(rules.model_dump())
    except ValidationError:
        raise RulesError("Las reglas superan los límites permitidos.") from None
    text = json.dumps(rules.model_dump(), ensure_ascii=False, indent=2)
    if len(text.encode("utf-8")) > MAX_RULES_BYTES:
        raise RulesError(f"{RULES_FILE} superaría 512 KB.")
    path = Path(data_dir) / RULES_FILE
    partial = path.with_name(RULES_FILE + ".tmp")
    partial.unlink(missing_ok=True)
    partial.write_text(text + "\n", encoding="utf-8")
    os.replace(partial, path)


# ---------------------------------------------------------------------------
# Coincidencias
# ---------------------------------------------------------------------------

_SEP = r"[\s\-_.:'’・]*"
_LATIN = "a-z0-9à-öø-ÿāēīōū"
_KANA = "ァ-ヺー"
_KR = r"(?:kamen[\s\-_]*rider|masked[\s\-_]*rider|仮面ライダー|假面騎士|假面骑士|(?<![a-z0-9])kr(?=\s))"
_HOLO = re.compile(r"hololive|holostars|ホロライブ")
_GLUED_EXT = re.compile(r"(\.(?:wav|mp4|mp3|m4a|flac|ogg|opus|webm|mkv))+$", re.IGNORECASE)
_COPY = re.compile(r"\s*\(\d{1,3}\)$")
_SUFFIX = re.compile(r"^(.*\S)\s+[-–—]\s+(\S.*)$", re.DOTALL)
_SEGMENTS = re.compile(r"[【】\[\]()（）「」『』/／×&,、|｜#]|\bfeat\.?|\bft\.|\bcover by\b")
# Palabras que describen la pista, no de dónde sale: nunca son un origen.
_GENERIC = re.compile(
    r"(?:op|ed)\d*|opening|ending|cover|full|lyrics?|video|official|ost|instrumental|mp3"
    r"|\d{2,3}k|mv|audio|music|theme|song|tv|size|ver|version|remix|karaoke|hd|4k"
)
# Detrás de una palabra corriente, esto la confirma como origen ("Bleach OP", "Persona 5").
_MARKER = re.compile(r"\s*(?:(?:op|ed)\d*|opening|ending|ost|theme|\d+|オープニング|エンディング|主題歌)(?![a-z])")
_JOIN = re.compile(r"\s*[&×]\s*")
_BRACKETS = re.compile(r"【([^【】]*)】|\[([^\[\]]*)\]|(?<!\S)\(([^()]*)\)|（([^（）]*)）")
# Un corchete unido así a lo de al lado es parte de una frase: quitarlo lo dejaría suelto.
_LINKED_LEFT = re.compile(r"(?:[&＆×+,、・]|(?<!\S)x|\b(?:feat\.?|ft\.|by))\s*$", re.IGNORECASE)
_LINKED_RIGHT = re.compile(r"\s*(?:[&＆×+,、・]|x(?!\S))", re.IGNORECASE)
_KR_MARK = re.compile(r"kr|(?:kamen|masked)[\s\-_]*rider|仮面ライダー")
_KR_NAMED = re.compile(rf"(?:{_KR_MARK.pattern})[\s\-_]*\S.*")
_DIVIDER = re.compile(r"(\s+[-–—|/]\s+|\s*[｜]\s*)")
_CLEAN = (
    re.compile(r"【[^】]*】"),
    re.compile(
        r"[\[(（][^\[\]()（）]*\b(?:official|cover|mv|m/v|music video|lyrics?|full ver\w*|audio)\b"
        r"[^\[\]()（）]*[\])）]",
        re.IGNORECASE,
    ),
    re.compile(r"\s*-\s*Topic\b"),
)


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def _loose(text: str) -> str:
    return " ".join(text.split()).casefold()


def key_of(text: str) -> str:
    return re.sub(r"[\s\-_.・]+", "", fold(text))


@lru_cache(maxsize=None)
def _body(alias: str) -> str:
    tokens = [t for t in re.split(r"[\s\-_.:'’・]+", fold(alias)) if t]
    return _SEP.join(re.escape(t) for t in tokens) or re.escape(fold(alias))


@lru_cache(maxsize=None)
def _pattern(alias: str) -> re.Pattern:
    """El alias como palabra suelta, no como trozo de otra."""
    text = fold(alias).strip()
    before = after = ""
    if re.match(f"[{_LATIN}]", text[0]):
        before = f"(?<![{_LATIN}])"
    if re.match(f"[{_LATIN}]", text[-1]):
        after = f"(?![{_LATIN}])"
    if len(text) <= 3 and re.fullmatch(f"[{_KANA}]+", text):
        before, after = f"(?<![{_KANA}])", f"(?![{_KANA}])"
    if len(text) <= 2 and re.fullmatch("[ぁ-ゖ]+", text):  # "こぼ" no está en "こぼれる"
        before, after = "(?<![ぁ-ゖ])", "(?![ぁ-ゖ])"
    return re.compile(before + _body(alias) + after)


@lru_cache(maxsize=None)
def _kr_pattern(alias: str) -> re.Pattern:
    """El alias pegado a "Kamen Rider"/"KR"."""
    after = f"(?![{_LATIN}])" if re.match(f"[{_LATIN}]", fold(alias)[-1]) else ""
    # "Kamen Rider x Kamen Rider" es un cruce, no el rider X.
    crossover = r"(?!\s*(?:kamen|masked|super|仮面))" if fold(alias) == "x" else ""
    return re.compile(_KR + r"[\s\-_:・「『]*" + _body(alias) + after + crossover)


@dataclass
class Item:
    name: str
    strong: list[str] = field(default_factory=list)
    weak: list[str] = field(default_factory=list)


def _same_rule(entry: Entry, names: Iterable[str]) -> Optional[int]:
    """Posición de la regla que ``entry`` amplía, si alguna."""
    keys = {key_of(entry.nombre), *map(key_of, entry.alias)}
    return next((i for i, name in enumerate(names) if key_of(name) in keys), None)


def listing(block: str, extra: Iterable[Entry]) -> list[dict]:
    """Todas las reglas de un grupo para mostrarlas, con los mismos cruces que ``_merge``.

    ``alias`` son los de fábrica; ``propias``, las posiciones de ``extra`` que
    pertenecen a la regla.
    """
    rows = [
        {"nombre": name, "alias": [a for a in (*strong, *weak) if a != name],
         "fabrica": True, "propias": []}
        for name, strong, weak in catalog.parse(block)
    ]
    for index, entry in enumerate(extra):
        name = safety.sanitize_file_name(entry.nombre)
        found = _same_rule(entry, (row["nombre"] for row in rows))
        if found is None:
            found = len(rows)
            rows.append({"nombre": name, "alias": [], "fabrica": False, "propias": []})
        rows[found]["nombre"] = name
        rows[found]["propias"].append(index)
    return rows


def _merge(block: str, extra: Iterable[Entry]) -> list[Item]:
    items = [Item(name, list(strong), list(weak)) for name, strong, weak in catalog.parse(block)]
    for entry in extra:
        name = safety.sanitize_file_name(entry.nombre)
        index = _same_rule(entry, (i.name for i in items))
        if index is None:
            index = len(items)
            items.append(Item(name))
        found = items[index]
        found.name = name  # el usuario puede elegir cómo se escribe
        for alias in (entry.nombre, *entry.alias):
            key = key_of(alias)
            if not key:
                continue
            short = len(key) <= 2 and key.isascii()
            (found.weak if short else found.strong).append(alias)
    return items


def _hits(text: str, items: list[Item], attr: str = "strong") -> list[tuple[int, int, Item]]:
    """Coincidencias sin solaparse, ganando la más larga; en orden de aparición."""
    found = [
        (m.start(), m.end(), item)
        for item in items
        for alias in getattr(item, attr)
        for m in _pattern(alias).finditer(text)
    ]
    found.sort(key=lambda h: (h[0] - h[1], h[0]))
    chosen: list[tuple[int, int, Item]] = []
    for start, end, item in found:
        if all(end <= s or start >= e for s, e, _ in chosen):
            chosen.append((start, end, item))
    return sorted(chosen, key=lambda h: h[0])


def _exact(text: str, items: list[Item], weak: bool = False) -> Optional[Item]:
    value = fold(text).strip()
    for item in items:
        aliases = item.strong + item.weak if weak else item.strong
        if any(_pattern(alias).fullmatch(value) for alias in aliases):
            return item
    return None


def _generic_words(words: list[str]) -> list[bool]:
    flags: list[bool] = []
    for word in words:
        parts = [p for p in re.split(r"[\-_.()\[\]【】]+", fold(word)) if p]
        number = bool(parts) and all(p.isdigit() for p in parts)
        flags.append(
            number and bool(flags) and flags[-1]  # "OP 2" sí; "Persona 5" no
            or bool(parts) and not number and all(_GENERIC.fullmatch(p) for p in parts)
        )
    return flags


def is_generic(text: str) -> bool:
    words = text.split()
    return bool(words) and all(_generic_words(words))


def _unique(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))


@dataclass
class Signals:
    """De más a menos fiable: canal, artista, título, etiquetas y descripción, playlist."""

    title: str
    channel: str = ""
    channel_url: str = ""
    artist: str = ""
    tags: tuple[str, ...] = ()
    description: str = ""
    playlist: str = ""
    n: Optional[int] = None  # número de pista, si se conoce

    def values(self) -> dict[str, str]:
        """Las variables del formato que no son título ni origen."""
        return {
            "canal": self.channel.strip(),
            "artista": self.artist.strip(),
            "playlist": self.playlist.strip(),
            "n": f"{self.n:02d}" if self.n else "",
        }


@dataclass
class Proposal:
    name: str  # nombre propuesto, sin extensión
    origin: Optional[str]
    status: str
    changes: bool
    reason: str


class Engine:
    def __init__(self, rules: Optional[Rules] = None, learned: Iterable[str] = ()) -> None:
        self.rules = rules or Rules()
        self.riders = _merge(catalog.RIDERS, self.rules.riders)
        self.sentai = _merge(catalog.SENTAI, self.rules.sentai)
        self.hololive = _merge(catalog.HOLOLIVE, self.rules.hololive)
        self.origins = _merge(catalog.ORIGINS, self.rules.origenes)
        self.channels = {
            key_of(k): safety.sanitize_file_name(v) for k, v in self.rules.canales.items()
        }
        self.learned = learn(learned)

    # -- origen ya escrito en el nombre --------------------------------------
    def parse_origin(self, suffix: str, strict: bool = False) -> Optional[tuple[str, str]]:
        """``(origen canónico, confianza)`` si el sufijo entero es un origen conocido.

        ``strict`` no admite nombres que no estén en las listas ("KR Nuevo").
        """
        text = unicodedata.normalize("NFKC", suffix).strip()
        low = text.casefold()
        match = re.fullmatch(r"(kr|kamen[\s\-]*rider|masked[\s\-]*rider|仮面ライダー)\s*(.+)", low)
        if match:
            rider = _exact(match.group(2), self.riders, weak=True)
            if rider:
                return f"KR {rider.name}", SURE
            flags = _generic_words(match.group(2).split())
            if not strict and match.group(1) == "kr" and not (flags[0] or flags[-1]):  # rider que aún no está
                return "KR " + text[2:].strip(), SURE
            return None
        rider = _exact(low, self.riders)
        if rider:
            return f"KR {rider.name}", PROBABLE
        for group in (self.sentai, self.origins):
            item = _exact(low, group, weak=group is self.origins)
            if item:
                return item.name, SURE
        holo = re.fullmatch(r"(?:(.*?)[\s,]*)?(?:hololive|ホロライブ)(?:[\s,]+(.*))?", low)
        if holo:
            rest = " ".join(p for p in holo.groups() if p).strip()
            if not rest:
                return "Hololive", SURE
            names = [_exact(p, self.hololive, weak=True) for p in re.split(r"\s*[,&×+]\s+|\s*[,&×]\s*", rest) if p]
            if all(names):
                return ", ".join(_unique(i.name for i in names)) + " Hololive", SURE
            # Ya termina en "Hololive" con alguien que no está en la lista.
            return (text, SURE) if not strict and low.endswith("hololive") else None
        names = [_exact(p, self.hololive, weak=True) for p in re.split(r"\s*[&×,、]\s*", low)]
        if len(names) > 1 and all(names) and not all(_is_common(i.name) for i in names):
            return ", ".join(_unique(i.name for i in names)) + " Hololive", PROBABLE
        member = _exact(low, self.hololive)
        if member:
            return f"{member.name} Hololive", PROBABLE
        return None

    # -- origen deducido de las señales ---------------------------------------
    def _pairs(self, text: str) -> list[tuple[int, str]]:
        """Integrantes unidos con "&" o "×", si al menos uno no es una palabra corriente."""
        both = [Item(i.name, i.strong + i.weak) for i in self.hololive]
        hits = _hits(text, both)
        return [
            (start, item.name)
            for first, second in zip(hits, hits[1:])
            if _JOIN.fullmatch(text[first[1]:second[0]])
            and not (_is_common(first[2].name) and _is_common(second[2].name))
            for start, _, item in (first, second)
        ]

    def _members(self, raw: str, context: bool, is_tags: bool = False) -> list[str]:
        text = fold(raw)
        found = [(start, item.name) for start, _, item in _hits(text, self.hololive)]
        found += self._pairs(text)
        if context:
            weak_hits = _hits(text, self.hololive, "weak")
            segments = {s.strip() for s in _SEGMENTS.split(text)}
            for start, end, item in weak_hits:
                word = text[start:end]
                # Los nombres que además son palabras corrientes solo cuentan aislados.
                adjacent = re.search(r"(?:hololive|ホロライブ)[\s\-_:/]*$", text[:start])
                if word in segments or adjacent or is_tags or not _is_common(item.name):
                    found.append((start, item.name))
        return _unique(name for _, name in sorted(found))

    def _rider(self, text: str) -> Optional[str]:
        found: list[tuple[int, int, str]] = []
        for item in self.riders:
            for alias in item.strong + item.weak:
                for m in _kr_pattern(alias).finditer(text):
                    found.append((0, m.start() * 1000 - len(m.group()), item.name))
            for alias in item.strong:
                for m in _pattern(alias).finditer(text):
                    found.append((1, m.start() * 1000 - len(m.group()), item.name))
        return min(found)[2] if found else None

    def _origin(self, text: str, label: str) -> Optional[str]:
        found = [(start, item.name) for start, _, item in _hits(text, self.origins)]
        segments = {s.strip() for s in _SEGMENTS.split(text)} if label == "etiquetas" else set()
        for start, end, item in _hits(text, self.origins, "weak"):
            before, after = text[:start].rstrip(), text[end:]
            bracketed = before.endswith(("【", "[", "(")) and after.lstrip().startswith(("】", "]", ")"))
            prefix = (not before or before.endswith("】")) and re.match(r"\s+[-–—]\s", after)
            if text[start:end] in segments or bracketed or (
                label in ("título", "playlist") and (_MARKER.match(after) or prefix)
            ):
                found.append((start, item.name))
        return min(found)[1] if found else None

    def detect(self, signals: Signals) -> Optional[tuple[str, str, str]]:
        """``(origen, confianza, señal)`` o ``None``."""
        for key in (signals.channel_url, signals.channel):
            remembered = self.channels.get(key_of(key)) if key else None
            if remembered:
                if remembered == "Hololive":
                    members = self._members(signals.title, True)
                    if members:
                        return ", ".join(members) + " Hololive", SURE, "canal recordado"
                return remembered, SURE, "canal recordado"

        tags = " / ".join(signals.tags)
        sources = [
            ("canal", signals.channel),
            ("artista", signals.artist),
            ("título", signals.title),
            ("etiquetas", tags),
            ("descripción", signals.description),
            ("playlist", signals.playlist),
        ]
        sources = [(label, str(value or "")[:MAX_SIGNAL]) for label, value in sources]
        everything = fold(" / ".join(value for _, value in sources))
        context = bool(
            _HOLO.search(everything) or _hits(everything, self.hololive) or self._pairs(everything)
        )

        def holo_origin(first: list[str], label: str) -> tuple[str, str, str]:
            members = list(first)
            if label in ("canal", "título"):
                members += self._members(signals.title[:MAX_SIGNAL], True)
            if not members:
                for name, value in sources[1:]:
                    members = self._members(value, True, name == "etiquetas")
                    if members:
                        label = name
                        break
            sure = SURE if label == "canal" else PROBABLE
            prefix = ", ".join(_unique(members))
            return f"{prefix} Hololive".strip(), sure, label

        for label, value in sources:
            if not value:
                continue
            text = fold(value)
            sure = SURE if label == "canal" else PROBABLE
            rider = self._rider(text)
            if rider:
                return f"KR {rider}", sure, label
            sentai = _hits(text, self.sentai)
            if sentai:
                return sentai[0][2].name, sure, label
            members = self._members(value, context, label == "etiquetas")
            if members or _HOLO.search(text):
                return holo_origin(members, label)
            origin = self._origin(text, label)
            if origin:
                return origin, sure, label
        return None

    # -- un nombre que ya sigue el formato del usuario -------------------------
    def read(self, stem: str) -> Optional[dict]:
        """Las variables de ``stem`` según el formato; ``None`` si no se puede leer.

        El formato de fábrica no pasa por aquí: lo lee el análisis de siempre. Con
        ``{origen}`` solo vale si lo leído es un origen conocido. Sin él no hay
        con qué comprobarlo: tienen que estar todas las variables.
        """
        formato = self.rules.formato
        if formato in (DEFAULT_FORMAT, "{titulo}"):
            return None
        used = _names(_tree(formato))
        optional = sorted(used - {"titulo", "origen"}) if "origen" in used else []
        weak = "origen" in used and _weak_origin(formato)
        if weak:
            values = self._read_known(stem, formato, optional)
            if values:
                return values
        for count in range(len(optional) + 1):
            for dropped in combinations(optional, count):
                for lazy in (False, True):
                    match = _reader(formato, dropped, lazy).fullmatch(stem)
                    if not match:
                        continue
                    values = match.groupdict()
                    if any(v != v.strip() or weak and _DANGLING.search(v) for v in values.values()):
                        continue
                    if weak and re.search(r"\s[-–—|]\s", values["origen"]):
                        continue  # "KR W - KR W" no es un rider nuevo
                    if "origen" not in used:
                        others = (values.get(k) for k in ("canal", "artista", "playlist"))
                        if any(value and self._known_origin(value) for value in others):
                            continue
                        return values
                    known = self._known_origin(values["origen"])
                    if known:
                        values["origen"], values["status"] = known
                        return values
        return None

    def _read_known(self, stem: str, formato: str, optional: list[str]) -> Optional[dict]:
        """Como ``read``, pero primero busca el origen conocido más largo del nombre."""
        glued = "" in _VAR.split(formato)[2:-1:2]  # sin nada entre variables, vale cualquier corte
        edges = [i for i in range(len(stem) + 1) if glued or i in (0, len(stem))
                 or not (stem[i - 1].isalnum() and stem[i].isalnum())]
        spans = {stem[a:b] for a in edges for b in edges if a < b}
        for text in sorted((t for t in spans if t == t.strip()), key=lambda t: (-len(t), t)):
            known = None
            for count in range(len(optional) + 1):
                for dropped in combinations(optional, count):
                    match = _reader.__wrapped__(formato, dropped, True, text).fullmatch(stem)
                    if not match or any(
                        v != v.strip() or _DANGLING.search(v) for v in match.groupdict().values()
                    ):
                        continue
                    known = known or self._known_origin(text, strict=True)
                    if not known:
                        break
                    values = match.groupdict()
                    values["origen"], values["status"] = known
                    return values
        return None

    def _known_origin(self, text: str, strict: bool = False) -> Optional[tuple[str, str]]:
        known = self.parse_origin(text, strict)
        if known:
            return known
        key = key_of(text)
        for name in self.channels.values():
            if key_of(name) == key:
                return name, SURE
        learned = self.learned.get(key)
        return (learned, SURE if learned == text else PROBABLE) if learned else None

    # -- propuesta -------------------------------------------------------------
    def clean(self, title: str) -> str:
        if not self.rules.limpiar_titulo:
            return title
        text = title
        for pattern in _CLEAN:
            text = pattern.sub(" ", text)
        if text != title:
            text = re.sub(r"\s+(?=[』」】\]）)])", "", text)
        text = " ".join(text.split()).strip(" -–—|/")
        return text or title

    def dedupe(self, title: str, origin: str) -> str:
        """Sin los tramos separados o corchetes que solo repiten el origen.

        Tiene que ser el nombre exacto o una forma sin información extra (la marca
        "hololive", "Kamen Rider W" por "KR W"). Un alias que sea una subserie o un
        título más largo ("Fate Stay Night" con origen "Fate") no se toca.
        """
        if not self.rules.quitar_repetidos:
            return title
        holo = origin == "Hololive" or origin.endswith(" Hololive")
        rider = origin.startswith("KR ")

        def repeated(piece: str) -> bool:
            text = piece.strip()
            key = key_of(text)
            if not key:
                return False
            if key == key_of(origin) or holo and key in ("hololive", "ホロライブ"):
                return True
            if not (rider and _KR_NAMED.fullmatch(fold(text))):
                return False
            known = self.parse_origin(text)
            return bool(known) and known[0] == origin

        def keeps_something(text: str) -> bool:
            words = text.strip(" -–—|/｜").split()
            return bool(words) and not all(_generic_words(words))

        text = title
        for match in reversed(list(_BRACKETS.finditer(title))):
            left, right = text[: match.start()], text[match.end():]
            if _LINKED_LEFT.search(left) or _LINKED_RIGHT.match(right):
                continue
            inner = next(g for g in match.groups() if g is not None)
            if repeated(inner):
                rest = _join(left, right)
                if keeps_something(rest):
                    text = rest
        parts = _DIVIDER.split(text)  # tramo, separador, tramo, …
        # "… - KR" delante de "- KR W" es la misma marca dos veces.
        while rider and len(parts) > 1 and _KR_MARK.fullmatch(fold(parts[-1]).strip()):
            del parts[-2:]
            text = "".join(parts)
        kept = [parts[0]] if not repeated(parts[0]) else []
        first_dropped = not kept
        for divider, part in zip(parts[1::2], parts[2::2]):
            if not repeated(part):
                kept += [divider, part] if kept else [part]
        cleaned = "".join(kept)
        if first_dropped and not keeps_something(cleaned):
            cleaned = text
        if cleaned == title:
            return title
        return " ".join(cleaned.split()).strip(" -–—|/｜") or title

    def unrepeat(self, title: str, values: dict[str, str]) -> str:
        """``title`` sin el origen, canal o artista que el formato va a poner a su lado.

        Sin esto, con un separador débil cada análisis añadiría otro.
        """
        formato = self.rules.formato
        if formato == DEFAULT_FORMAT:  # ahí ya se ocupa ``dedupe``
            return title
        parts = _VAR.split(formato)  # texto, variable, texto, …
        names = parts[1::2]
        found = [
            (name, values[name], 2 * names.index(name) + 1)
            for name in ("origen", "canal", "artista")
            if name in names and values.get(name)
        ]
        before = None
        while title != before:
            before = title
            for name, value, i in found:
                title = self._cut_value(title, name, value, parts, i)
        return title

    def _cut_value(self, title: str, name: str, value: str, parts: list[str], i: int) -> str:
        at_end = i > parts.index("titulo")
        literal = parts[i - 1] if at_end else parts[i + 1]
        # Separador del formato con espacios opcionales; si es solo espacio o lleva letras
        # ("x", "feat."), el espacio es obligatorio para no partir palabras.
        space = r"\s+" if not literal.strip() or re.search(r"[^\W_]", literal) else r"\s*"
        sep = "".join(
            space if piece.isspace() else re.escape(piece) for piece in re.split(r"(\s+)", literal)
        )
        brackets = {b: a for a, b in _PAIRS.items()} if not at_end else _PAIRS
        wrap = r"\s*".join(re.escape(brackets[c]) for c in literal[::-1] if c in brackets)

        def is_value(text: str) -> bool:
            text = text.strip()
            if not key_of(text):
                return False
            if key_of(text) == key_of(value):
                return True
            return name == "origen" and self.parse_origin(text) == (value, SURE)

        cuts = range(1, len(title)) if at_end else range(len(title) - 1, 0, -1)  # el más largo antes
        for j in cuts:
            if at_end:
                joint = re.search(f"(?:{sep})$", title[:j])
                tail = re.search(rf"\s*{wrap}\s*$", title[j:])
                if joint and tail and is_value(title[j:][: tail.start()]):
                    rest = title[: joint.start()].strip()
                    if rest:
                        return rest
            else:
                head = re.match(rf"\s*{wrap}\s*", title[:j])
                joint = re.match(sep, title[j:])
                if head and joint and is_value(title[:j][head.end():]):
                    rest = title[j + joint.end():].strip()
                    if rest:
                        return rest
        return title

    def suggest(self, current: str, origin: str) -> str:
        """``current`` con un origen que viene de fuera (una búsqueda)."""
        match = _COPY.search(current)
        stem, copy = (current[: match.start()], match.group()) if match else (current, "")
        read = self.read(stem)
        if read:
            title = self.dedupe(self.clean(read["titulo"]), origin)
            title = self.unrepeat(title, {**read, "origen": origin})
            return format_name(self.rules.formato, {**read, "titulo": title, "origen": origin}) + copy
        split = _SUFFIX.match(stem)
        # Si el final ya era un origen, se sustituye: no se acumulan dos.
        if split and (
            key_of(split.group(2)) == key_of(origin)
            or self.parse_origin(split.group(2))
            or origin.startswith("KR ") and _KR_MARK.fullmatch(fold(split.group(2)).strip())
        ):
            stem = split.group(1)
        title = self.clean(stem)
        if "origen" in _names(_tree(self.rules.formato)):
            title = self.unrepeat(self.dedupe(title, origin), {"origen": origin})
        return format_name(self.rules.formato, {"titulo": title, "origen": origin}) + copy

    def propose(self, signals: Signals) -> Proposal:
        current = signals.title
        stem, copy = current, ""
        match = _COPY.search(stem)
        if match:
            stem, copy = stem[: match.start()], match.group()
        formato = self.rules.formato
        with_origin = "origen" in _names(_tree(formato))

        def result(
            title_part: str, origin: str, status: str, reason: str, values: Optional[dict] = None
        ) -> Proposal:
            cleaned = self.clean(title_part)
            # Sin {origen} en el formato, quitarlo del título lo perdería del todo.
            deduped = self.dedupe(cleaned, origin) if with_origin else cleaned
            values = {**(values or signals.values()), "origen": origin}
            unrepeated = self.unrepeat(deduped, values)
            name = format_name(formato, {**values, "titulo": unrepeated}) + copy
            # Si tras quitar lo repetido solo cambian mayúsculas o espacios, no hay cambio.
            same = unrepeated != deduped and _loose(name) == _loose(current)
            changes = name != current and not same
            if not changes:
                name, status, reason = current, SURE, "ya conforme"
            else:
                if unrepeated != title_part and status == SURE:  # se quita texto: que lo mire
                    status = PROBABLE
                if unrepeated != cleaned:
                    reason += " · sin repetidos"
            return Proposal(name, origin, status, changes, reason)

        read = self.read(_GLUED_EXT.sub("", stem) if with_origin else stem)
        if read and not with_origin:
            return Proposal(current, None, SURE, False, "ya conforme")
        if read:
            # Lo que el nombre no traiga se completa con las señales (p. ej. el canal).
            read.update({k: v for k, v in signals.values().items() if not read.get(k)})
            title, origin = read["titulo"], read["origen"]
            if origin == "Hololive":
                members = self._members(title, True)
                if members:
                    return result(title, ", ".join(members) + " Hololive", PROBABLE, "título", read)
            return result(title, origin, read["status"], "origen del nombre", read)

        def cut(text: str) -> tuple[str, str]:
            split = _SUFFIX.match(text)
            if not split:
                return text, ""
            return split.group(1), _GLUED_EXT.sub("", split.group(2)).strip() or split.group(2)

        title, suffix = cut(stem)
        # "Rola - KR W - OP": el "OP" describe la pista; se une al título.
        tail: list[str] = []
        while suffix and is_generic(suffix):
            tail.insert(0, suffix)
            stem = title
            title, suffix = cut(stem)
        if tail:
            if suffix and self.parse_origin(suffix):
                title = " ".join([title, *tail])
            else:
                title, suffix = " ".join([stem, *tail]), ""
                stem = title

        def keep(reason: str) -> Proposal:
            return Proposal(current, None, REVIEW, False, reason)

        if suffix:
            known = self.parse_origin(suffix)
            if known:
                origin, status = known
                if origin == "Hololive":
                    members = self._members(title, True)
                    if members:
                        return result(title, ", ".join(members) + " Hololive", PROBABLE, "título")
                return result(title, origin, status, "origen del nombre")
            learned = self.learned.get(key_of(suffix))
            if learned:
                status = SURE if learned == suffix else PROBABLE
                return result(title, learned, status, "sufijo repetido en la carpeta")

        if suffix:
            # "Gozyuger OP": el origen va al final y lo demás pasa al título.
            words = suffix.split()
            flags = _generic_words(words)
            first, last = 0, len(words)
            while first < last and flags[first]:
                first += 1
            while last > first and flags[last - 1]:
                last -= 1
            known = self.parse_origin(" ".join(words[first:last])) if last - first < len(words) else None
            if known:
                extra = words[:first] + words[last:]
                return result(" ".join([title, *extra]), known[0], PROBABLE, "origen del nombre")

        found = self.detect(replace(signals, title=stem) if tail else signals)
        if not found:
            return keep("origen no reconocido")
        origin, status, label = found
        # "… - KR" no dice qué rider: se completa en vez de añadir otro final.
        if suffix and origin.startswith("KR ") and _KR_MARK.fullmatch(fold(suffix).strip()):
            return result(title, origin, PROBABLE, label)
        if not suffix:
            return result(title if tail else stem, origin, status, label)
        # Sufijo desconocido que nombra un origen junto a otras palabras: no se adivina.
        if self.detect(Signals(title=suffix)):
            return keep("el final del nombre no está claro")
        return result(stem, origin, PROBABLE, label)


_COMMON = frozenset(
    "Sora Mel Aki Aqua Miko Mio Flare Noel Marine Coco Luna Choco Ina Ame Ao Su Niko Vivi Anya "
    "Reine Sana Fauna Towa Nene Lui Iroha Hajime Kanade Subaru Zeta Polka Botan Elizabeth".split()
)


def _is_common(name: str) -> bool:
    return name in _COMMON


def _join(left: str, right: str) -> str:
    """Une lo que rodeaba a un corchete sin dejar espacios pegados a otro."""
    left, right = left.rstrip(), right.lstrip()
    tight = left.endswith(tuple("『「【[（(")) or right.startswith(tuple("』」】]）)"))
    return f"{left}{'' if tight else ' '}{right}"


def _portable(text: str) -> str:
    """Sin los caracteres que Windows no admite en un nombre."""
    if not re.search(r'[<>:"/\\|?*\x00-\x1f]', text):
        return text
    text = re.sub(r'\s*[:|]\s*', " - ", text)
    text = re.sub(r"[/\\]", " ", text).replace('"', "'")
    return " ".join(re.sub(r"[<>?*\x00-\x1f]", "", text).split())


def learn(stems: Iterable[str]) -> dict[str, str]:
    """Sufijos que se repiten; cada variante apunta a la escritura más usada."""
    spellings: dict[str, Counter] = {}
    for stem in stems:
        match = _SUFFIX.match(_COPY.sub("", stem))
        if match:
            suffix = _GLUED_EXT.sub("", match.group(2)).strip()
            if suffix and not is_generic(suffix) and not _KR_MARK.fullmatch(fold(suffix)):
                spellings.setdefault(key_of(suffix), Counter())[suffix] += 1
    return {
        # A igual uso, se prefiere la que no está toda en mayúsculas o minúsculas.
        key: min(found, key=lambda s: (-found[s], s.isupper() or s.islower(), s))
        for key, found in spellings.items()
        if sum(found.values()) > 1
    }

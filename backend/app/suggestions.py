"""Sugiere reglas nuevas: frases repetidas en los nombres que ninguna regla reconoce. Sin IA.

``suggest`` es puro: recibe los nombres sin extensión y las reglas.

Importa dónde sale cada frase: en la parte de origen (tras el último " - " o entre
paréntesis o corchetes) dice mucho más que en medio del título.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Iterator

from . import naming
from .common_words import is_common

MIN_FILES = 3
MAX_SUGGESTIONS = 50
MAX_WORDS = 4
MAX_PHRASE = 80  # lo que admite el nombre de una regla
# Parte de sus archivos en los que hay que verla en su sitio.
SINGLE_WORD_IN_ORIGIN = 0.8  # una palabra sola, como origen
COMMON_IN_ORIGIN = 0.6  # frase de palabras corrientes, como origen (o tramo entero)
PERSON_ALONE = 0.6  # nombre de persona, como origen o tramo entero
COVERED_BY_LONGER = 0.6  # ya recogida por una frase más larga
SAME_ORIGIN = 0.8

# Lo que separa un tramo de otro: una frase nunca los cruza.
_CUT = re.compile(
    r"[【】\[\](){}<>「」『』《》/／\\×&,、;|｜#+~〜=!?¿¡\"“”*•♪]+|\s[-–—]+\s|:\s|\bfeat\b\.?|\bft\b\.?|\bcover by\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\s\-_.:'’・]+")
_GLUE = frozenset(("-", ".", "'", "’"))  # "A-One", "Sonic.exe": una sola palabra escrita
_DASH = re.compile(r"\s+[-–—]\s+")
_LIST = re.compile(r"\s*[&×,、+/／]+\s*")  # une nombres de una lista
_OPEN, _CLOSE = "[({<【「『《", "])}>】」』》"
# Hiragana o katakana tras los kanji del apellido: "鷹嶺ルイ" -> "鷹嶺".
_FAMILY = re.compile(r"([一-鿿]{2,})[ぁ-ヿ]+")
# Describen la pista, no de dónde sale.
_GENERIC = frozenset(
    "op ed opening ending full remix cover feat ft official lyrics lyric video mv pv music audio "
    "ost theme song songs instrumental karaoke nightcore amv gmv edit remaster remastered extended "
    "short shorts ver version size tv hd hq 4k original sub subs subbed español spanish english "
    "japanese jpn jp eng romaji kanji vocal vocals mix prod vs wav mp3 mp4 flac m4a "
    "歌ってみた 歌って みた 踊ってみた カバー オリジナル 公式 主題歌 オープニング エンディング フル "
    "hololive holostars ホロライブ kr kamen masked rider sentai super 仮面ライダー "
    "mashup eurobeat latino french anniversary season insert character covered covers live "
    "epic remixed rmx bootleg arrange arranged arrangement acoustic orchestral piano guitar "
    "metal rock edm lofi reggaeton trap dubstep nu-metal jazz salsa bachata cumbia "
    "mixed extend preview teaser trailer soundtrack bgm ep album single demo cv".split()
)
# Palabras vacías: no pueden empezar ni terminar una frase.
_EMPTY = frozenset(
    "a an and are as at be by for from i in is it its me my no not of on or so the to we with you "
    "your al con de del el en la las lo los mi mis para por que se su sus tu un una y wa ga ni wo".split()
)
_LEADING = frozenset(("the", "no"))  # sí pueden empezar un título: "No Straight Roads"
_NUMBER = re.compile(r"(?:op|ed)?\d+(?:st|nd|rd|th|k|p)?")


def key_of(text: str) -> str:
    """Igual para mayúsculas, puntos, guiones, espacios y ancho completo."""
    return "".join(_WORD.findall(naming.fold(text)))


def _stop(word: str) -> bool:
    return word in _GENERIC or word in _EMPTY or bool(_NUMBER.fullmatch(word))


@dataclass
class _Phrase:
    words: tuple[str, ...]
    files: dict[int, str] = field(default_factory=dict)  # posición del archivo -> nombre
    spellings: Counter = field(default_factory=Counter)
    groups: Counter = field(default_factory=Counter)
    origin: set[int] = field(default_factory=set)  # archivos donde va como origen
    alone: set[int] = field(default_factory=set)  # donde es un tramo entero
    weight: dict[int, int] = field(default_factory=dict)
    compound: bool = False  # escrita con guion o punto: "A-One"
    rule: tuple[str, str] | None = None  # (grupo, regla) a la que le falta este alias

    def share(self, numbers: set[int]) -> float:
        return len(numbers) / len(self.files)

    def common(self) -> bool:
        return all(_stop(w) or is_common(w) for w in self.words)

    def worth(self) -> bool:
        """Si merece sugerirse o es una palabra de título que se repite."""
        if self.rule:
            return True
        if len(self.words) == 1:
            return not is_common(self.words[0]) and self.share(self.origin) >= SINGLE_WORD_IN_ORIGIN
        if not self.common() or self.share(self.origin) >= COMMON_IN_ORIGIN:
            return True
        return (
            (self.compound or len(self.words) > 2)
            and self.share(self.alone) >= COMMON_IN_ORIGIN
        )

    def person(self) -> bool:
        """Parece el nombre de alguien: "Yukine Chris"."""
        return (
            self.rule is None
            and 2 <= len(self.words) <= MAX_WORDS
            and self.words[0] not in _LEADING
            and not self.common()
            and all(s[0].isupper() or not s[0].isascii() for w in self.spellings for s in _WORD.findall(w))
            and self.share(self.alone | self.origin) >= PERSON_ALONE
        )


@dataclass
class _Found:
    words: tuple[str, ...]
    surface: str
    group: str
    segment: int
    origin: bool
    alone: bool
    compound: bool


def _known(engine: naming.Engine) -> tuple[list[naming.Item], set[str]]:
    """Lo que ya cubre una regla: alias que valen solos y claves de todos los nombres."""
    remembered = [naming.Item(name, [name]) for name in engine.channels.values() if name]
    items = [*engine.sentai, *engine.hololive, *engine.origins, *remembered]
    keys = {key_of(a) for i in [*items, *engine.riders] for a in (i.name, *i.strong, *i.weak)}
    # Los riders sueltos ("Black", "Drive") son palabras corrientes: en medio de un
    # título no tapan nada.
    strong = [*items, *(naming.Item(i.name, i.strong) for i in engine.riders)]
    return strong, keys


def _blank(text: str, items: list[naming.Item], riders: list[naming.Item]) -> str:
    """``text`` (NFKC) con un corte donde una regla ya reconoce algo."""
    low = text.casefold()
    if len(low) != len(text):  # "ß" cambia de largo: se trabaja en minúsculas
        text = low
    spans = [(start, end) for start, end, _ in naming._hits(low, items)]
    if re.search(naming._KR, low):
        spans += [
            match.span()
            for item in riders
            for alias in (*item.strong, *item.weak)
            for match in naming._kr_pattern(alias).finditer(low)
        ]
    for start, end in spans:
        text = text[:start] + "|" * (end - start) + text[end:]
    return text


def _segments(text: str) -> Iterator[tuple[str, bool, bool]]:
    """``(tramo, va como origen, sigue en lista al anterior)``."""
    dashes = list(_DASH.finditer(text))
    suffix = dashes[-1].end() if dashes else len(text) + 1
    depth = start = 0
    cut = ""
    for match in [*_CUT.finditer(text), None]:
        end = match.start() if match else len(text)
        segment = text[start:end]
        if segment.strip():
            yield segment, depth > 0 or start >= suffix, bool(_LIST.fullmatch(cut))
            cut = ""
        if match:
            cut += match.group()
            depth += sum(c in _OPEN for c in match.group())
            depth = max(0, depth - sum(c in _CLOSE for c in match.group()))
            start = match.end()


def _phrases(text: str) -> Iterator[_Found]:
    """Cada frase candidata, y dónde va."""
    for number, (segment, origin, _) in enumerate(_segments(text)):
        words = list(_WORD.finditer(segment))
        folded = [w.group().casefold() for w in words]
        # glued[i]: la palabra i va pegada a la anterior y no se pueden separar.
        glued = [False] + [segment[a.end():b.start()] in _GLUE for a, b in zip(words, words[1:])]
        glued.append(False)
        solid = [i for i, word in enumerate(folded) if not _stop(word)]
        for first in range(len(words)):
            if glued[first]:
                continue
            if _stop(folded[first]) and folded[first] not in _LEADING and not glued[first + 1]:
                continue
            for last in range(first, min(first + MAX_WORDS, len(words))):
                if glued[last + 1] or (_stop(folded[last]) and not glued[last]):
                    continue
                if all(_stop(w) for w in folded[first:last + 1]):
                    continue
                surface = segment[words[first].start(): words[last].end()]
                key = "".join(folded[first:last + 1])
                short = len(key) < (3 if key.isascii() else 2)
                if short or len(surface) > MAX_PHRASE or not any(c.isalpha() for c in key):
                    continue
                if first and folded[first - 1] in ("kr", "rider"):
                    group = "riders"
                elif folded[last + 1:last + 2] in (["hololive"], ["ホロライブ"]):
                    group = "hololive"
                else:
                    group = "origenes"
                yield _Found(
                    tuple(folded[first:last + 1]), surface, group, number, origin,
                    alone=all(first <= i <= last for i in solid),
                    compound=any(glued[first + 1:last + 1]),
                )


def _partial_names(engine: naming.Engine) -> dict[str, str]:
    """Apellido o nombre suelto de un alias de Hololive -> la regla a la que le falta."""
    owners: dict[str, set[str]] = {}
    for item in engine.hololive:
        for alias in (*item.strong, *item.weak):
            words = _WORD.findall(naming.fold(alias))
            family = _FAMILY.fullmatch(words[0]) if len(words) == 1 else None
            parts = words if len(words) > 1 else [family.group(1)] if family else []
            for part in parts:
                if len(part) >= (3 if part.isascii() else 2) and not (_stop(part) or is_common(part)):
                    owners.setdefault(part, set()).add(item.name)
    return {part: names.pop() for part, names in owners.items() if len(names) == 1}


def _same_origin(
    people: list[str], phrases: dict[str, _Phrase], origins: dict[int, str]
) -> dict[str, str]:
    """Persona -> origen conocido que llevan (casi) todos sus archivos, si lo comparte con otra."""
    found = {}
    for key in people:
        seen = Counter(origins[n] for n in phrases[key].files if n in origins)
        for origin, count in seen.most_common(1):
            if count >= SAME_ORIGIN * len(phrases[key].files):
                found[key] = origin
    shared = Counter(found.values())
    return {key: origin for key, origin in found.items() if shared[origin] > 1}


def _clusters(people: list[str], links: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Personas unidas entre sí (directa o indirectamente), de dos en adelante."""
    parent = {key: key for key in people}

    def root(key: str) -> str:
        while parent[key] != key:
            parent[key] = key = parent[parent[key]]
        return key

    for a, b in links:
        if a in parent and b in parent:
            parent[root(a)] = root(b)
    clusters: dict[str, list[str]] = {}
    for key in people:
        clusters.setdefault(root(key), []).append(key)
    return [keys for keys in clusters.values() if len(keys) > 1]


def _inside(short: tuple[str, ...], long: tuple[str, ...]) -> bool:
    return len(short) < len(long) and any(
        long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1)
    )


def _spellings(phrase: _Phrase) -> list[str]:
    # A igual uso, se prefiere la que no está toda en mayúsculas o minúsculas.
    return sorted(
        phrase.spellings,
        key=lambda s: (-phrase.spellings[s], s.isupper() or s.islower(), s),
    )


def _score(phrases: list[_Phrase]) -> float:
    weight: dict[int, float] = {}
    for phrase in phrases:
        single = len(phrase.words) == 1
        for number, value in phrase.weight.items():
            weight[number] = max(weight.get(number, 0), value / 2 if single else value)
    return sum(weight.values())


def _suggestion(phrases: list[_Phrase], rule: tuple[str, str] | None) -> dict:
    """De una frase, o de varias personas que salen de lo mismo (``posible_origen``)."""
    one = len(phrases) == 1
    spelled = [_spellings(p) for p in phrases]
    names = [s[0] for s in spelled]
    files: dict[int, str] = {}
    for phrase in phrases:
        files.update(phrase.files)
    # Primero un nombre de cada uno, para que ninguno se quede fuera del límite.
    aliases = names + [alias for s in spelled for alias in s[1:]]
    return {
        "nombre": names[0],
        "alias": aliases[1:50] if one else aliases[:50],
        "grupo": rule[0] if rule else Counter(
            group for p in phrases for group in p.groups.elements()
        ).most_common(1)[0][0],
        "regla": rule[1] if rule else None,
        "posible_origen": not one,
        "archivos": len(files),
        "ejemplos": [files[n] for n in sorted(files)][:3],
    }


def suggest(stems: Iterable[str], rules: naming.Rules) -> list[dict]:
    engine = naming.Engine(rules)
    items, known = _known(engine)
    ignored = set(map(key_of, rules.ignoradas))
    partial = _partial_names(engine)
    origin_names = {item.name for item in engine.origins}
    phrases: dict[str, _Phrase] = {}
    origins: dict[int, str] = {}  # archivo -> origen conocido que ya lleva
    links: set[tuple[str, str]] = set()
    for number, stem in enumerate(stems):
        name = naming._GLUED_EXT.sub("", naming._COPY.sub("", stem))
        name = unicodedata.normalize("NFKC", name)
        if suffix := naming._SUFFIX.match(name):
            parsed = engine.parse_origin(suffix.group(2), strict=True)
            if parsed and parsed[0] in origin_names:
                origins[number] = parsed[0]
        text = _blank(name, items, engine.riders)
        alone: dict[int, str] = {}  # tramo -> frase que lo ocupa entero
        for found in _phrases(text):
            key = "".join(found.words)
            if key in known:
                continue
            phrase = phrases.setdefault(key, _Phrase(found.words))
            phrase.files[number] = stem
            phrase.spellings[found.surface] += 1
            phrase.groups[found.group] += 1
            if found.origin:
                phrase.origin.add(number)
            if found.alone:
                phrase.alone.add(number)
                alone[found.segment] = key
            phrase.compound |= found.compound
            value = 5 if found.origin else 3 if found.alone else 1
            phrase.weight[number] = max(value, phrase.weight.get(number, 0))
        for segment, (_, _, listed) in enumerate(_segments(text)):
            if listed and segment in alone and segment - 1 in alone:
                links.add((alone[segment - 1], alone[segment]))

    for key, phrase in phrases.items():
        if len(phrase.words) == 1 and key in partial:
            phrase.rule = ("hololive", partial[key])
    repeated = [(k, p) for k, p in phrases.items() if len(p.files) >= MIN_FILES and p.worth()]
    # Las frases largas primero: "Outcome Memories" se queda con "Outcome" y "Memories"
    # cuando salen (casi) en los mismos archivos.
    repeated.sort(key=lambda kp: (-len(kp[1].words), -len(kp[1].files), kp[0]))
    kept: list[tuple[str, _Phrase]] = []
    for key, phrase in repeated:
        covered: set[int] = set()
        for _, other in kept:
            if _inside(phrase.words, other.words):
                covered |= phrase.files.keys() & other.files.keys()
        if len(covered) < COVERED_BY_LONGER * len(phrase.files):
            kept.append((key, phrase))
    # Se quitan al final: así las palabras de una frase ignorada tampoco vuelven solas.
    left = {key: phrase for key, phrase in kept if key not in ignored}

    people = sorted(
        (k for k, p in left.items() if p.person()), key=lambda k: (-len(left[k].files), k)
    )
    shared = _same_origin(people, left, origins)
    by_origin: dict[str, str] = {}
    links |= {(key, by_origin.setdefault(origin, key)) for key, origin in shared.items()}

    ranked: list[tuple[float, str, list[_Phrase], tuple[str, str] | None]] = []
    for keys in _clusters(people, links):
        seen = {shared.get(k) for k in keys} - {None}
        rule = ("origenes", seen.pop()) if len(seen) == 1 else None
        members = [left.pop(k) for k in keys]
        ranked.append((_score(members), keys[0], members, rule))
    ranked += [(_score([p]), k, [p], p.rule) for k, p in left.items()]
    ranked.sort(key=lambda r: (-r[0], r[1]))
    return [_suggestion(members, rule) for _, _, members, rule in ranked[:MAX_SUGGESTIONS]]

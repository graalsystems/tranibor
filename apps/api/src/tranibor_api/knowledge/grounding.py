# SPDX-License-Identifier: Apache-2.0
"""What a distilled principle states is checked against what it cites (S88-02, ADR 0246 §10).

The distiller is a model, and its prompt asks it not to invent figures and to keep disagreeing sources
apart. A prompt is not a guarantee (ADR 0010). What a mechanism can check, without a model:

1. **A figure a principle states is in what it cites.** A figure is a number with a unit (`30 days`,
   `90 jours`, `12 characters`, `99.9 %`). Each one the statement holds must occur in the text of at least
   one cited source (the cited section when the document has it, the whole document otherwise), or the
   principle is dropped and the reason said. A model that writes "30 days" where the documents say
   "one year" publishes nothing.
2. **A principle whose sources disagree is marked.** For each unit the statement uses, the sentences of
   each cited source that share at least two words with the statement are read: when one source holds the
   statement's figure and another holds only different figures of the same unit, the principle is
   *disputed* and the conflict lists both excerpts, verbatim. A merge that folded "30 days" (document A)
   and "one year" (document B) into one principle citing both is caught here.
3. **Two principles that give one subject different figures are a conflict.** Same title (normalised),
   figures of the same unit with no value in common, different documents.
4. **A conflict the merge reports is kept only when its documents say it**: each side names a candidate
   and a document it cited; the excerpt shown is that document's own sentence, found by the platform, and
   at least two distinct citations must remain.

The platform never chooses a side: the skill lists where the sources disagree and tells the agent to say
so and cite both. Limits, said plainly: a figure written differently on each side ("14 days", "two
weeks") is not recognised as the same; a statement that drops the figure ("logs are kept for a defined
period") is not checked; a section of many figures of one unit may read as a disagreement.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from tranibor_core.outline import find, outline

#: Bumped whenever these checks change: a stored merge answer checked by older rules is not reused.
GROUNDING_VERSION = "1"
#: How long an excerpt of a document may be in the skill.
EXCERPT_CHARS = 300
#: How many conflicts a skill lists.
MAX_CONFLICTS = 30
#: Words a statement and a sentence must share for the sentence to speak of the same thing.
SHARED_WORDS = 2

# Units, each spelling to its canonical name. French spellings are data the corpora hold.
_UNITS: dict[str, str] = {
    "%": "percent", "percent": "percent", "per cent": "percent",
    "pour cent": "percent",  # lang: fr-ok
    "day": "day", "days": "day",
    "jour": "day", "jours": "day", "j": "day",  # lang: fr-ok
    "week": "week", "weeks": "week",
    "semaine": "week", "semaines": "week",  # lang: fr-ok
    "month": "month", "months": "month",
    "mois": "month",  # lang: fr-ok
    "year": "year", "years": "year", "yr": "year", "yrs": "year",
    "an": "year", "ans": "year", "année": "year", "années": "year",  # lang: fr-ok
    "hour": "hour", "hours": "hour", "h": "hour", "hr": "hour", "hrs": "hour",
    "heure": "hour", "heures": "hour",  # lang: fr-ok
    "minute": "minute", "minutes": "minute", "min": "minute", "mins": "minute",
    "second": "second", "seconds": "second", "sec": "second",
    "seconde": "second", "secondes": "second",  # lang: fr-ok
    "character": "character", "characters": "character", "chars": "character",
    "caractère": "character", "caractères": "character",  # lang: fr-ok
    "bit": "bit", "bits": "bit",
    "kb": "kilobyte", "ko": "kilobyte", "mb": "megabyte", "mo": "megabyte",
    "gb": "gigabyte", "go": "gigabyte", "tb": "terabyte", "to": "terabyte",
    "kib": "kilobyte", "mib": "megabyte", "gib": "gigabyte", "tib": "terabyte",
    "€": "eur", "eur": "eur", "euro": "eur", "euros": "eur",
    "usd": "usd", "dollar": "usd", "dollars": "usd",
    "attempt": "attempt", "attempts": "attempt",
    "tentative": "attempt", "tentatives": "attempt",  # lang: fr-ok
    "user": "user", "users": "user",
    "utilisateur": "user", "utilisateurs": "user",  # lang: fr-ok
}  # fmt: skip
# Small numbers written as words, in the two languages the corpora are known to use.
_WORDS: dict[str, str] = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15",
    "twenty": "20", "thirty": "30", "sixty": "60", "ninety": "90",
    "un": "1", "une": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5",  # lang: fr-ok
    "sept": "7", "huit": "8", "neuf": "9", "dix": "10", "onze": "11", "douze": "12",  # lang: fr-ok
    "quinze": "15", "vingt": "20", "trente": "30", "soixante": "60",  # lang: fr-ok
    "quatre-vingt-dix": "90",  # lang: fr-ok
}  # fmt: skip
#: French byte units that are also English words: a unit only when written with a capital (`10 Go`).
_CAPITALISED = frozenset({"ko", "mo", "go", "to"})
_UNIT = "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
_WORD = "|".join(sorted((re.escape(w) for w in _WORDS), key=len, reverse=True))
#: A number (digits, thousands grouped by a space or a comma, a decimal point or comma) or a number word,
#: then a unit. Neither may be glued to a letter on either side, so `v2`, `TLS 1.3`, `2026` are no figures.
_FIGURE = re.compile(
    rf"(?<![\w.,])(?P<number>\d{{1,3}}(?:[   ,]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?|{_WORD})"
    rf"\s?(?P<unit>{_UNIT})(?![\w])",
    re.IGNORECASE,
)
_GROUPED = re.compile(r"(\d{1,3}(?:[ ,]\d{3})+)([.,]\d+)?")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n+")
_TOKEN = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
#: Words too common to say two sentences speak of the same thing.
_STOP_WORDS = (
    "that this with from have been must shall should will each every their there which when where",
    "into than only also more most such other they them these those what your over under about after",
    "before between within without upon being does done made make",
    "dans pour avec plus être sont cette ces tous toutes tout leur leurs",  # lang: fr-ok
    "nous vous elle elles mais donc sans sous chez entre après avant aussi",  # lang: fr-ok
    "doit doivent peut peuvent fait faire",  # lang: fr-ok
)
_STOP = frozenset(" ".join(_STOP_WORDS).split())


#: Units of one dimension compare after conversion: `12 months` is `1 year`, `2 weeks` is `14 days`.
_SCALE: dict[str, tuple[str, float]] = {
    "second": ("duration", 1.0), "minute": ("duration", 60.0), "hour": ("duration", 3600.0),
    "day": ("duration", 86400.0), "week": ("duration", 604800.0),
    "month": ("duration", 2629746.0), "year": ("duration", 31556952.0),
    "kilobyte": ("data", 2.0**10), "megabyte": ("data", 2.0**20),
    "gigabyte": ("data", 2.0**30), "terabyte": ("data", 2.0**40),
}  # fmt: skip
#: Two magnitudes this close are one figure (a month is 30 or 31 days, a gigabyte 1000 or 1024 megabytes).
TOLERANCE = 0.03


@dataclass(frozen=True, order=True)
class Figure:
    value: str
    unit: str

    @property
    def dimension(self) -> str:
        return _SCALE.get(self.unit, (self.unit, 1.0))[0]

    @property
    def magnitude(self) -> float:
        return float(self.value) * _SCALE.get(self.unit, (self.unit, 1.0))[1]

    def same(self, other: Figure) -> bool:
        """The same quantity, whatever unit of its dimension each is written in."""
        if self.dimension != other.dimension:
            return False
        a, b = self.magnitude, other.magnitude
        return abs(a - b) <= TOLERANCE * max(abs(a), abs(b))

    def __str__(self) -> str:
        return f"{self.value} {self.unit}"


def _any_same(found: Iterable[Figure], wanted: Iterable[Figure]) -> bool:
    wanted = list(wanted)
    return any(f.same(w) for f in found for w in wanted)


def _number(raw: str) -> str | None:
    word = _WORDS.get(raw.lower())
    if word is not None:
        return word
    text = raw.replace(" ", " ").replace(" ", " ")
    if grouped := _GROUPED.fullmatch(text):
        # Grouped thousands: `10 000`, `10,000`, `1 500,5`. What follows the last group is a decimal part.
        head, tail = grouped.group(1), grouped.group(2)
        text = re.sub(r"[ ,]", "", head) + ("." + tail[1:] if tail else "")
    else:
        text = text.replace(",", ".")
    try:
        return format(Decimal(text).normalize(), "f")
    except InvalidOperation:
        return None


def figures(text: str) -> set[Figure]:
    """The figures a text states: `{Figure("30", "day"), Figure("99.9", "percent")}`."""
    found: set[Figure] = set()
    for match in _FIGURE.finditer(text):
        written = match.group("unit")
        if written.lower() in _CAPITALISED and not written[0].isupper():
            continue  # `1 to 5 days`: the word, not terabytes
        value = _number(match.group("number"))
        unit = _UNITS.get(written.lower())
        if value is not None and unit is not None:
            found.add(Figure(value, unit))
    return found


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text.casefold()).encode("ascii", "ignore").decode("ascii")


def words(text: str) -> set[str]:
    """The content words of a text, accents and case aside: what says two sentences share a subject."""
    return {w for w in _TOKEN.findall(_plain(text)) if w not in _STOP}


def sentences(text: str) -> list[str]:
    return [" ".join(s.split()) for s in _SENTENCE_END.split(text) if s.strip()]


def _spaced(text: str) -> str:
    return " ".join(text.split()).casefold()


def excerpt(sentence: str) -> str:
    text = " ".join(sentence.split()).replace("`", "'")
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1].rstrip() + "…"


class Document(Protocol):
    @property
    def filename(self) -> str: ...

    @property
    def markdown(self) -> str: ...


def cited_text(document: Document, section: str) -> str:
    """The cited section's text when the document has that section, else the whole document."""
    if section:
        found = find(outline(document.markdown), section)
        if found is not None:
            return document.markdown[found.start : found.end]
    return document.markdown


@dataclass
class Grounded:
    principles: list[dict[str, Any]] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)


def _side(document: str, section: str, sentence: str) -> dict[str, str]:
    return {"document": document, "section": section, "excerpt": excerpt(sentence)}


def _evidence(text: str, subject: set[str], dimension: str) -> list[tuple[str, set[Figure]]]:
    """The sentences of `text` that speak of the subject, each with its figures of `dimension`."""
    found = []
    for sentence in sentences(text):
        held = {f for f in figures(sentence) if f.dimension == dimension}
        if held and len(words(sentence) & subject) >= SHARED_WORDS:
            found.append((sentence, held))
    return found


def _disputes(principle: dict[str, Any], texts: list[tuple[dict[str, str], str]]) -> list[dict[str, Any]]:
    """Point 2: the principle's own sources, read for each dimension its statement's figures have."""
    stated = figures(principle["statement"])
    subject = words(principle["statement"]) | words(principle["title"])
    conflicts = []
    for dimension in sorted({f.dimension for f in stated}):
        values = [f for f in stated if f.dimension == dimension]
        agree: list[dict[str, str]] = []
        disagree: list[dict[str, str]] = []
        for cited, text in texts:
            evidence = _evidence(text, subject, dimension)
            if not evidence:
                continue
            holding = [s for s, held in evidence if _any_same(held, values)]
            if holding:
                agree.append(_side(cited["document"], cited["section"], holding[0]))
            else:
                disagree.append(_side(cited["document"], cited["section"], evidence[0][0]))
        if agree and disagree:
            conflicts.append(
                {"subject": principle["title"], "found_by": "figures", "sides": agree + disagree}
            )
    return conflicts


def _title_key(title: str) -> str:
    return " ".join(sorted(words(title))) or _spaced(title)


def _holding(
    principle: dict[str, Any], dimension: str, by_name: dict[str, Document]
) -> dict[str, str] | None:
    """The first cited sentence holding one of the principle's figures of `dimension`, in its own words."""
    values = [f for f in figures(principle["statement"]) if f.dimension == dimension]
    for cited in principle["sources"]:
        document = by_name.get(cited["document"])
        if document is None:
            continue
        for sentence in sentences(cited_text(document, cited["section"])):
            if _any_same((f for f in figures(sentence) if f.dimension == dimension), values):
                return _side(cited["document"], cited["section"], sentence)
    return None


def _across(principles: Sequence[dict[str, Any]], by_name: dict[str, Document]) -> list[dict[str, Any]]:
    """Point 3: two principles of one subject whose figures of a shared dimension never agree."""
    conflicts = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for principle in principles:
        groups.setdefault(_title_key(principle["title"]), []).append(principle)
    for group in groups.values():
        for i, first in enumerate(group):
            for second in group[i + 1 :]:
                a, b = figures(first["statement"]), figures(second["statement"])
                shared = {f.dimension for f in a} & {f.dimension for f in b}
                docs_a = {s["document"] for s in first["sources"]}
                docs_b = {s["document"] for s in second["sources"]}
                if not shared or docs_a == docs_b:
                    continue
                if any(
                    _any_same((f for f in a if f.dimension == d), (f for f in b if f.dimension == d))
                    for d in shared
                ):
                    continue
                dimension = min(shared)
                sides = [side for p in (first, second) if (side := _holding(p, dimension, by_name))]
                if len(sides) == 2:
                    conflicts.append({"subject": first["title"], "found_by": "principles", "sides": sides})
                    first["disputed"] = second["disputed"] = True
    return conflicts


def _closest(text: str, statement: str) -> str | None:
    """The sentence of `text` that best says what `statement` says: most shared words, its figures first."""
    subject, stated = words(statement), figures(statement)
    best: tuple[int, int, str] | None = None
    for sentence in sentences(text):
        shared = len(words(sentence) & subject)
        if shared < SHARED_WORDS:
            continue
        score = (int(_any_same(figures(sentence), stated)), shared, sentence)
        if best is None or score[:2] > best[:2]:
            best = score
    return best[2] if best else None


def reported(
    raw: Iterable[Any], corpus: Sequence[Document], candidates: Sequence[dict[str, Any]] = ()
) -> tuple[list[dict[str, Any]], list[str]]:
    """Point 4: the conflicts a merge reports. Each side names a candidate (its statement, word for word)
    and a document that candidate cited; the excerpt shown is then the document's own sentence that says
    it, never the model's words. A side that names no candidate, or whose document holds no such
    sentence, is dropped; a conflict needs two sides from two citations."""
    by_name = {d.filename.lower(): d for d in corpus}
    cited_by: dict[str, set[str]] = {}
    for candidate in candidates:
        statement = _spaced(str(candidate.get("statement") or ""))
        for source in candidate.get("sources") or []:
            cited_by.setdefault(statement, set()).add(str(source.get("document") or "").lower())
    kept: list[dict[str, Any]] = []
    dropped: list[str] = []
    for conflict in list(raw or [])[: MAX_CONFLICTS * 2]:
        if not isinstance(conflict, dict):
            continue
        subject = str(conflict.get("subject") or "").strip()[:120] or "a subject"
        sides: list[dict[str, str]] = []
        for side in conflict.get("sides") or []:
            if not isinstance(side, dict):
                continue
            name = str(side.get("document") or "").strip().lower()
            statement = str(side.get("statement") or "").strip()
            document = by_name.get(name)
            if document is None or name not in cited_by.get(_spaced(statement), set()):
                continue
            section = str(side.get("section") or "").strip()
            sentence = _closest(cited_text(document, section), statement)
            if sentence is None:
                continue
            entry = _side(document.filename, section, sentence)
            if entry not in sides:
                sides.append(entry)
        if len({(s["document"], s["section"]) for s in sides}) < 2:
            dropped.append(f"the conflict on “{subject}”: fewer than two sides found in their documents")
            continue
        kept.append({"subject": subject, "found_by": "model", "sides": sides})
    return kept, dropped


def ground(
    principles: Sequence[dict[str, Any]],
    corpus: Sequence[Document],
    reported_conflicts: Sequence[dict[str, Any]] = (),
) -> Grounded:
    """Points 1 to 3 over principles already `checked()` (each cites documents of `corpus`), and the
    model's own conflicts (already through `reported`) added after them."""
    by_name = {d.filename: d for d in corpus}
    out = Grounded()
    for raw in principles:
        principle = {**raw, "sources": list(raw["sources"])}
        texts = [(s, cited_text(by_name[s["document"]], s["section"])) for s in principle["sources"]]
        held: set[Figure] = set().union(*(figures(text) for _, text in texts)) if texts else set()
        missing = sorted(f for f in figures(principle["statement"]) if not _any_same(held, [f]))
        if missing:
            shown = ", ".join(str(f) for f in missing)
            out.dropped.append(f"“{principle['title']}”: states {shown}, which none of its sources holds")
            continue
        disputes = _disputes(principle, texts)
        if disputes:
            principle["disputed"] = True
            out.conflicts.extend(disputes)
        out.principles.append(principle)
    out.conflicts.extend(_across(out.principles, by_name))
    out.conflicts.extend(reported_conflicts)
    seen: set[tuple[tuple[str, str, str], ...]] = set()
    unique = []
    for conflict in out.conflicts:
        key = tuple(sorted((s["document"], s["section"], s["excerpt"]) for s in conflict["sides"]))
        if key not in seen and len(conflict["sides"]) >= 2:
            seen.add(key)
            unique.append(conflict)
    out.conflicts = unique[:MAX_CONFLICTS]
    return out

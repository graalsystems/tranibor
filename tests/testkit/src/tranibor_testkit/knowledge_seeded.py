# SPDX-License-Identifier: Apache-2.0
"""The seeded knowledge corpus (S88-04, ADR 0246 §11): its documents, its labels and a judge that answers
from them.

The corpus lives in `apps/api/tests/fixtures/knowledge_seeded/`: about thirty short policy documents in
English and in French, with 20 planted contradictions (4 of each kind: `figure`, `deadline`, `normative`,
`definition`, `version`), 10 scope traps that look like contradictions and are not, and 3 pairs of near
duplicates. `labels.yaml` names each pair by file and by the exact sentence of each side.

This module is in the test kit, not in the API's `knowledge` package, because it is test code that reads a
test fixture: the kit is imported by the API's suite, the orchestrator's (the audit, S88-09) and by a
`make evals` step (S88-12), and is never part of an image.

A French line carries `<!-- lang: fr-ok -->`, the escape of `tools/check_english.py` written as a Markdown
comment; `Document.text` is the file without those comments, the text a knowledge base would be given.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

import yaml

#: The corpus's directory in a checkout of the repository.
CORPUS = Path(__file__).resolve().parents[4] / "apps" / "api" / "tests" / "fixtures" / "knowledge_seeded"

PlantedKind = Literal["figure", "deadline", "normative", "definition", "version"]
PLANTED_KINDS: tuple[PlantedKind, ...] = ("figure", "deadline", "normative", "definition", "version")
TrapKind = Literal["environment", "exception", "homonym"]
#: The verdicts of ADR 0246 §5.
VerdictKind = Literal["contradiction", "outdated", "scope", "refinement", "duplicate", "compatible"]

_ESCAPE = re.compile(r" ?<!-- lang: fr-ok -->")
_WORD = re.compile(r"\w+")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Document:
    file: str
    lang: Literal["en", "fr"]
    #: The file as committed, escape comments included.
    raw: str

    @property
    def text(self) -> str:
        """The document without the `lang: fr-ok` comments of its French lines."""
        return _ESCAPE.sub("", self.raw)

    @property
    def title(self) -> str:
        return self.text.splitlines()[0].removeprefix("# ").strip()


@dataclass(frozen=True)
class Side:
    file: str
    sentence: str


@dataclass(frozen=True)
class LabelledPair:
    """A planted contradiction (`kind` one of `PLANTED_KINDS`) or a trap (`kind == "trap"`, `trap` says
    which). For `version`, side `a` is the older statement."""

    id: str
    kind: PlantedKind | Literal["trap"]
    subject: str
    a: Side
    b: Side
    why: str = ""
    trap: TrapKind | None = None


@dataclass(frozen=True)
class NearDuplicate:
    id: str
    a: str
    b: str


@dataclass(frozen=True)
class SeededCorpus:
    documents: dict[str, Document]
    contradictions: tuple[LabelledPair, ...]
    traps: tuple[LabelledPair, ...]
    near_duplicates: tuple[NearDuplicate, ...]

    @property
    def pairs(self) -> tuple[LabelledPair, ...]:
        """Every labelled pair, the contradictions first."""
        return self.contradictions + self.traps

    def of_kind(self, kind: str) -> tuple[LabelledPair, ...]:
        return tuple(pair for pair in self.pairs if pair.kind == kind)


def _side(raw: dict[str, str]) -> Side:
    return Side(file=raw["file"], sentence=raw["sentence"])


def _pair(raw: dict[str, object], *, trap: bool) -> LabelledPair:
    return LabelledPair(
        id=str(raw["id"]),
        kind="trap" if trap else cast(PlantedKind, raw["kind"]),
        subject=str(raw["subject"]),
        a=_side(cast(dict[str, str], raw["a"])),
        b=_side(cast(dict[str, str], raw["b"])),
        why=str(raw.get("why", "")),
        trap=cast(TrapKind, raw["trap"]) if trap else None,
    )


def load(root: Path = CORPUS) -> SeededCorpus:
    """The corpus under `root`: every document `labels.yaml` lists, read from its file, and the labels."""
    labels = yaml.safe_load((root / "labels.yaml").read_text(encoding="utf-8"))
    documents = {
        entry["file"]: Document(
            file=entry["file"], lang=entry["lang"], raw=(root / entry["file"]).read_text(encoding="utf-8")
        )
        for entry in labels["documents"]
    }
    return SeededCorpus(
        documents=documents,
        contradictions=tuple(_pair(raw, trap=False) for raw in labels["contradictions"]),
        traps=tuple(_pair(raw, trap=True) for raw in labels["traps"]),
        near_duplicates=tuple(
            NearDuplicate(id=raw["id"], a=raw["a"], b=raw["b"]) for raw in labels["near_duplicates"]
        ),
    )


def shingles(text: str, size: int = 5) -> frozenset[tuple[str, ...]]:
    """The word `size`-shingles of `text`, lower-cased (ADR 0246 §2)."""
    words = _WORD.findall(text.lower())
    return frozenset(tuple(words[i : i + size]) for i in range(len(words) - size + 1))


def jaccard(first: Iterable[object], second: Iterable[object]) -> float:
    left, right = set(first), set(second)
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _normalised(text: str) -> str:
    return _SPACE.sub(" ", text).strip().casefold()


def occurs(sentence: str, passage: str) -> bool:
    """Whether `sentence` is in `passage`, whitespace and case aside (the quote check of ADR 0246 §6)."""
    return _normalised(sentence) in _normalised(passage)


@dataclass(frozen=True)
class Verdict:
    """One judgement of a pair of passages, in the shape of ADR 0246 §5: the two quotes are given for
    `contradiction` and `outdated` only, in the order of the passages judged."""

    verdict: VerdictKind
    quote_a: str = ""
    quote_b: str = ""
    subject: str = ""
    why: str = ""


@dataclass
class SeededJudge:
    """A fake judge (ADR 0005) that answers from the labels: `contradiction` for a planted pair whose two
    labelled sentences are both present, one in each passage (`outdated` for a `version` pair), `scope`
    for a trap, `compatible` otherwise. Every call is recorded, so a test can count them."""

    corpus: SeededCorpus
    calls: list[tuple[str, str]] = field(default_factory=list)

    def judge(self, passage_a: str, passage_b: str) -> Verdict:
        self.calls.append((passage_a, passage_b))
        for pair in self.corpus.pairs:
            quotes = self._quotes(pair, passage_a, passage_b)
            if quotes is None:
                continue
            if pair.kind == "trap":
                return Verdict("scope", subject=pair.subject, why=pair.why)
            verdict: VerdictKind = "outdated" if pair.kind == "version" else "contradiction"
            return Verdict(
                verdict,
                quotes[0],
                quotes[1],
                pair.subject,
                pair.why or f"the two documents state {pair.subject} differently",
            )
        return Verdict("compatible")

    @staticmethod
    def _quotes(pair: LabelledPair, passage_a: str, passage_b: str) -> tuple[str, str] | None:
        first, second = pair.a.sentence, pair.b.sentence
        if occurs(first, passage_a) and occurs(second, passage_b):
            return first, second
        if occurs(second, passage_a) and occurs(first, passage_b):
            return second, first
        return None

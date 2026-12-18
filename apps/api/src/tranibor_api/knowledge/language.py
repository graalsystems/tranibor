# SPDX-License-Identifier: Apache-2.0
"""The search language of a built-in knowledge base (S93-04).

PostgreSQL ranks with text-search configurations: the `simple` one finds a word as written (identifiers,
product names, versions), a language's one also finds its other forms ("factures" for "facture"). A base
has one `language`, from the closed list below, `simple` by default so that nothing changes for an existing
base. A search over a base of another language asks BOTH: the verbatim match stays, the language's match
adds to it (see `index._full_text`).

SQLite, the test database, has no text-search configurations. The in-process ranking therefore folds accents
(as it always did) and applies, per language, the LIGHT suffix rules below: plural and feminine endings,
a few verb endings. They are not a stemmer: they are explicit, deterministic and good enough for the tests
to prove that the language reaches the ranking. A stemmer's real behaviour is PostgreSQL's, and was not run
where this was written (S93-04).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

#: The languages a base may take, mapped to the PostgreSQL text-search configuration each one uses.
LANGUAGES: Final[dict[str, str]] = {
    "simple": "simple",
    "french": "french",
    "english": "english",
    "german": "german",
    "spanish": "spanish",
    "italian": "italian",
    "dutch": "dutch",
    "portuguese": "portuguese",
}
DEFAULT = "simple"

_WORD = re.compile(r"[a-z0-9]+")
#: A word of the query for a language's own configuration: accents kept (the configuration's dictionary
#: knows them), no underscore, nothing a `tsquery` could read as an operator.
_UNICODE_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_MIN_STEM = 3

#: Per language, passes of `(suffix, replacement)` rules over the accent-folded word: in a pass, the first
#: rule that matches and leaves a stem of at least three letters applies; then the next pass.
_RULES: Final[dict[str, tuple[tuple[tuple[str, str], ...], ...]]] = {
    "french": (
        (("eaux", "eau"), ("aux", "al"), ("s", ""), ("x", "")),
        (("e", ""),),
    ),
    "english": (
        (("ies", "y"), ("sses", "ss"), ("ss", "ss"), ("us", "us"), ("s", "")),
        (("ing", ""), ("ed", "")),
    ),
    "german": ((("en", ""), ("er", ""), ("e", ""), ("n", ""), ("s", "")),),
    "spanish": ((("es", ""), ("s", "")), (("o", ""), ("a", ""))),
    "italian": ((("i", ""), ("e", ""), ("a", ""), ("o", "")),),
    "dutch": ((("en", ""), ("s", "")), (("e", ""),)),
    "portuguese": ((("oes", "ao"), ("es", ""), ("s", "")), (("o", ""), ("a", ""))),
}


def valid(language: str) -> bool:
    return language in LANGUAGES


def config_of(language: str) -> str:
    """The PostgreSQL configuration name of a language; an unknown one reads as `simple`."""
    return LANGUAGES.get(language, LANGUAGES[DEFAULT])


def fold(text: str) -> str:
    """Lower case, accents removed."""
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode("ascii")


def stem(word: str, language: str) -> str:
    """The light normal form of one folded word in a language (`simple`: the word itself)."""
    for rules in _RULES.get(language, ()):
        for suffix, replacement in rules:
            if word.endswith(suffix) and len(word) - len(suffix) >= _MIN_STEM:
                word = word[: len(word) - len(suffix)] + replacement
                break
    return word


def tokens(text: str, language: str = DEFAULT) -> list[str]:
    """The tokens an in-process search counts: every word as written (folded) and, in a language, its
    normal form as well, so that a term stays findable verbatim."""
    found: list[str] = []
    for word in _WORD.findall(fold(text)):
        found.append(word)
        if language != DEFAULT:
            normal = stem(word, language)
            if normal != word:
                found.append(normal)
    return found


def query_terms(query: str) -> list[str]:
    """The words of a query for a language's PostgreSQL configuration, sorted and without repeats."""
    return sorted({word.lower() for word in _UNICODE_WORD.findall(query)})

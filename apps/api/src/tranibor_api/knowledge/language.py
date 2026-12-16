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

Both backends ignore accents and read punctuation as a space, the way `fold` and `embeddings.words` do: on
PostgreSQL the stored text goes through `folded_sql` before its configuration (#3084). Until then the query
was folded and the stored text was not, so an accented word was found by neither spelling in a `simple`
base, and `4412` did not find `ZX-4412` (the parser read `-4412` as one signed number).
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


#: `fold` on PostgreSQL, for a text column before its text-search configuration reads it: NFKD, its combining
#: marks dropped, every ASCII punctuation mark a space. Every function is IMMUTABLE, so a generated column can
#: use it. The case is the configuration's (every dictionary lowers). The ranges are written as `\u` escapes
#: of PostgreSQL's regular expressions, so the SQL holds no colon a bound parameter could be read from.
FOLDED_SQL = (
    r"regexp_replace(regexp_replace(normalize({column}, NFKD), '[\u0300-\u036f]', '', 'g'), "
    r"'[\u0021-\u002f\u003a-\u0040\u005b-\u0060\u007b-\u007e]', ' ', 'g')"
)


def folded_sql(column: str) -> str:
    """The SQL of a text column folded as `fold` folds a query (see `FOLDED_SQL`)."""
    return FOLDED_SQL.format(column=column)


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
    """The words of a query for a language's PostgreSQL configuration, sorted and without repeats: each word
    as written (the configuration's dictionary knows its accents) and folded, since `search_tsv_lang` holds
    both forms of the text (`index.fill_language`)."""
    written = {word.lower() for word in _UNICODE_WORD.findall(query)}
    return sorted(written | {plain for word in written for plain in _WORD.findall(fold(word))})

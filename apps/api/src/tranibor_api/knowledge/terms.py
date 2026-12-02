# SPDX-License-Identifier: Apache-2.0
"""What a question asks the PostgreSQL full-text index (S88-15): its content words, not every word.

A question is a sentence. Joined word by word with `|`, "quelle est la politique de sécurité" asked for
`la` and `de` as much as for `sécurité`, and `ts_rank_cd` then ranked a passage of `de la de la` above
the one that answered. The words every sentence has (English and French, the languages of the bases
so far) are left out of the query, never out of the index: a stop word cannot drive a rank it is not
asked for, and a later list can ask them again without a reindex.

The words keep their accents and their case here: PostgreSQL folds both sides with the same function
(`tranibor_search_text`, migration `20261201_1500`), so the question and the passage cannot be
normalised two ways. The in-process ranking of SQLite (`embeddings.words`) does not use this module.
"""

from __future__ import annotations

import re
import unicodedata

#: A word: letters and digits, as the in-process ranking cuts them, accents kept.
_WORD = re.compile(r"[^\W_]+")

#: The words of every sentence in English, one space between two.
_ENGLISH = (
    "a about after all also an and any are as at be been before but by can could did do does for from had",
    "has have how i if in into is it its may me must my no not of on or our should so than that the their",
    "them then there these they this those to us was we were what when where which who whom why will with",
    "would you your",
)
#: The same in French, folded (they are compared folded); the single letters and `qu` are what an
#: elision leaves (`l'`, `d'`, `qu'`).
_FRENCH = (
    "au aux avec ce ces cet cette combien comment dans de des doit du elle elles en",  # lang: fr-ok
    "est et ete etre eu faut il ils je la le les leur leurs lui ma mais meme mes moi",  # lang: fr-ok
    "mon ne nos notre nous ou par pas peut pour pourquoi quand que quel quelle",  # lang: fr-ok
    "quelles quels qui quoi sa sans se ses son sont sur ta te tes toi ton tu un une",  # lang: fr-ok
    "vos votre vous y c d j l m n qu s t",  # lang: fr-ok
)
#: The words of every sentence, folded (lower case, no accents).
STOPWORDS = frozenset(" ".join((*_ENGLISH, *_FRENCH)).split())


def _folded(word: str) -> str:
    return unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode("ascii")


def query_terms(question: str) -> list[str]:
    """The question's content words, lower-cased, accents kept, each once, in the question's order."""
    found: dict[str, None] = {}
    for word in _WORD.findall(question.lower()):
        if _folded(word) not in STOPWORDS:
            found.setdefault(word, None)
    return list(found)


def full_text_query(question: str) -> str:
    """The text given to `websearch_to_tsquery`: the content words joined by `or`, or `""` when there
    is none. `or` is websearch's OR, and it is a stop word: it never reaches the query as a term."""
    return " or ".join(query_terms(question))

# SPDX-License-Identifier: Apache-2.0
"""What a question asks the PostgreSQL full-text index (S88-15): its content words, not every word.

A question is a sentence. Joined word by word with `|`, a French question asked for its articles as much as
for its subject, and `ts_rank_cd` then ranked a passage of `de la de la` above the one that answered. The
words every sentence has (English and French, the languages of the bases so far) are left out of the
verbatim (`simple`) query, never out of the index: a stop word cannot drive a rank it is not asked for, and a
later list can ask them again without a reindex. A language's own configuration (S93-04) drops its own stop
words already.

The words are compared folded (lower case, no accents), as `embeddings.words` cuts them and as the stored
text is folded on PostgreSQL (`language.folded_sql`, #3084). The in-process ranking of SQLite (BM25) gives a
word every chunk holds almost no weight, and does not use this module.
"""

from __future__ import annotations

from collections.abc import Iterable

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


def content_words(folded: Iterable[str]) -> list[str]:
    """The folded words of a question that are not stop words, sorted and each once: what the verbatim
    full-text query asks. A question of stop words alone asks nothing."""
    return sorted({word for word in folded if word not in STOPWORDS})

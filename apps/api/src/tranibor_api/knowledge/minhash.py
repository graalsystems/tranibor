# SPDX-License-Identifier: Apache-2.0
"""Near duplicates by a mechanism: MinHash signatures and locality-sensitive bands (S88-06, ADR 0246 §2).

Two versions of one policy in one base are the most likely source of its contradictions, and the sha256
of their bytes cannot see them: a changed date is another digest. Each converted document gets a MinHash
signature (256 permutations over its word 5-shingles, accents and case aside, its OKF header removed),
written when it is converted. The fraction of equal positions between two signatures estimates the Jaccard
similarity of their shingles; documents whose signatures share one band (32 bands of 8) are compared, and a
pair at or above `THRESHOLD` is reported. No model, no quadratic scan: a base of thousands of documents is
compared in the time it takes to bucket their bands.

Computing a signature is CPU-bound: it runs in the conversion's worker process (`offload`), never on the
API's event loop (S39-26).
"""

from __future__ import annotations

import hashlib
import struct
from collections import defaultdict
from collections.abc import Iterable, Sequence

from . import okf
from .embeddings import words

#: Permutations of a signature, and how they are banded: 32 bands of 8 rows. A pair at Jaccard 0.8 shares
#: a band with probability 1 - (1 - 0.8^8)^32 ≈ 0.997; a pair at 0.5, 1 - (1 - 0.5^8)^32 ≈ 0.12.
#: The estimate errs by about ±0.03 at 256 permutations (at 128, a pair of a true 0.84 read 0.73).
PERMUTATIONS = 256
BANDS, ROWS = 32, 8
#: Word shingles: five words say a sentence's own wording, not its vocabulary.
SHINGLE = 5
#: The estimated similarity at and above which two documents are reported as near duplicates: 0.7, below the
#: 0.8 a lightly edited copy reaches, so that the estimate's error does not hide one (the seeded corpus's
#: pairs, at a true 0.84 to 0.87, estimate 0.79 to 0.88; its unrelated documents stay under 0.4).
THRESHOLD = 0.7
_PRIME = (1 << 61) - 1
_MAX = (1 << 32) - 1


def _seeds() -> list[tuple[int, int]]:
    """Fixed coefficients: the same document gives the same signature on every replica and release."""
    seeds = []
    for n in range(PERMUTATIONS):
        digest = hashlib.blake2b(f"tranibor-minhash-{n}".encode(), digest_size=16).digest()
        a, b = struct.unpack("<QQ", digest)
        seeds.append((a % (_PRIME - 1) + 1, b % _PRIME))
    return seeds


_SEEDS = _seeds()


def _shingles(markdown: str) -> set[int]:
    tokens = words(okf.split(markdown)[1])
    found = set()
    # A text shorter than a shingle is one shingle of all its words.
    for i in range(max(len(tokens) - SHINGLE + 1, 1 if tokens else 0)):
        text = " ".join(tokens[i : i + SHINGLE]).encode()
        found.add(int.from_bytes(hashlib.blake2b(text, digest_size=8).digest(), "little"))
    return found


def signature(markdown: str) -> list[int] | None:
    """The document's signature, or `None` when it has no words to compare."""
    shingles = _shingles(markdown)
    if not shingles:
        return None
    return [min(((a * h + b) % _PRIME) & _MAX for h in shingles) for a, b in _SEEDS]


def similarity(first: Sequence[int], second: Sequence[int]) -> float:
    """The estimated Jaccard similarity of two documents' shingles."""
    if len(first) != PERMUTATIONS or len(second) != PERMUTATIONS:
        return 0.0
    return sum(x == y for x, y in zip(first, second, strict=True)) / PERMUTATIONS


def near_duplicates(
    signed: Iterable[tuple[str, Sequence[int]]], threshold: float = THRESHOLD
) -> list[tuple[str, str, float]]:
    """`(first id, second id, estimated similarity)` for each pair at or above `threshold`, most alike
    first. Only pairs that share a band are compared."""
    signatures = {key: list(value) for key, value in signed if value and len(value) == PERMUTATIONS}
    buckets: dict[tuple[int, tuple[int, ...]], list[str]] = defaultdict(list)
    for key, value in signatures.items():
        for band in range(BANDS):
            buckets[(band, tuple(value[band * ROWS : (band + 1) * ROWS]))].append(key)
    candidates = {
        (a, b) if a < b else (b, a)
        for members in buckets.values()
        if len(members) > 1
        for i, a in enumerate(members)
        for b in members[i + 1 :]
    }
    pairs = []
    for a, b in candidates:
        estimate = similarity(signatures[a], signatures[b])
        if estimate >= threshold:
            pairs.append((a, b, round(estimate, 3)))
    return sorted(pairs, key=lambda pair: (-pair[2], pair[0], pair[1]))

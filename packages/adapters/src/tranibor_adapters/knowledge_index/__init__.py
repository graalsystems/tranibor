# SPDX-License-Identifier: Apache-2.0
"""An external knowledge index the platform queries and never fills (ADR 0291).

A large corpus is served from an index that another system loads: this family reads it for a person,
passing the principals that person holds, and shows citations. `base` holds the shape every index has,
`ecphoria` speaks Ecphoria's documents API, and `fakes.knowledge_index` is the scriptable fake.
"""

from __future__ import annotations

from .base import (
    IndexDocument,
    IndexFilters,
    IndexHit,
    IndexRefusedError,
    IndexSearch,
    IndexStats,
    IndexUnavailableError,
    KnowledgeIndexAdapter,
)

__all__ = [
    "IndexDocument",
    "IndexFilters",
    "IndexHit",
    "IndexRefusedError",
    "IndexSearch",
    "IndexStats",
    "IndexUnavailableError",
    "KnowledgeIndexAdapter",
]

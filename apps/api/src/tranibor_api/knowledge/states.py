# SPDX-License-Identifier: Apache-2.0
"""The states of a knowledge document that the code reads together."""

from __future__ import annotations

#: A document whose markdown is good: `index_failed` is converted but not searchable (#3370), so it is
#: read, exported and distilled like a `ready` one; only the search index lacks it.
READABLE_STATES = ("ready", "index_failed")

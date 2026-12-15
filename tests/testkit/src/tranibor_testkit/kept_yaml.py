# SPDX-License-Identifier: Apache-2.0
"""A YAML text parsed once per process (the test kit).

The suites read the same files over and over (the catalogue, the plugins' manifests, the fixtures'
workflows) through PyYAML's parser written in Python: a quarter of the API suite's time when it was measured
(2026-12-14). The parser and its errors are the product's own; only its answer for a text it has already read
is kept, pickled, so each caller receives its own copy."""

from __future__ import annotations

import pickle
from typing import Any

import yaml

_MOST = 5_000
_installed: list[bool] = []


def keep_yaml() -> None:
    """Keep what `yaml.load` and `yaml.safe_load` answer for a text, under any safe loader."""
    if _installed:
        return
    _installed.append(True)
    load: Any = yaml.load
    kept: dict[tuple[Any, str | bytes], bytes] = {}

    def kept_load(stream: Any, Loader: Any) -> Any:  # noqa: N803 - PyYAML's own name for it
        safe = isinstance(Loader, type) and issubclass(Loader, yaml.SafeLoader)
        if not safe or not isinstance(stream, str | bytes):
            return load(stream, Loader)
        known = kept.get((Loader, stream))
        if known is not None:
            return pickle.loads(known)
        document = load(stream, Loader)
        try:
            copy = pickle.dumps(document, pickle.HIGHEST_PROTOCOL)
        except Exception:  # a loader that builds something of its own: parsed each time
            return document
        if len(kept) >= _MOST:
            kept.clear()
        kept[(Loader, stream)] = copy
        return document

    yaml.load = kept_load

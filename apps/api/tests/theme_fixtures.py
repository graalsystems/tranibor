"""A neutral sample theme for the tests. Never a real brand: the community edition is public."""

from __future__ import annotations

import copy
from typing import Any

SAMPLE_THEME: dict[str, Any] = {
    "schema_version": 1,
    "id": "sample",
    "product_name": "Sample",
    "default_mode": "light",
    "tokens": {
        "light": {
            "background": "#f7f9f8",
            "sidebar": "#eef2f0",
            "primary": "#0b6e4f",
            "primary-hover": "#095a40",
            "primary-text": "#0b6e4f",
            "ring": "#0b6e4f",
        },
        "dark": {
            "primary": "#1f7a5a",
            "primary-hover": "#18654a",
            "primary-text": "#5fd3a6",
            "ring": "#5fd3a6",
        },
    },
    "radius": {"control": 2, "surface": 4, "pill": 0},
    "fonts": {
        "title": {
            "family": "Sample Serif",
            "weight": 300,
            "faces": [{"src": "/api/v1/theme-assets/sample-serif.woff2", "weight": 300, "style": "normal"}],
        }
    },
    "logo": "/api/v1/theme-assets/logo.svg",
    "favicon": "/api/v1/theme-assets/favicon.svg",
    "footer": {"text": "Operated by Sample"},
}


#: The same palette in the legacy `--tranibor-*` names (no `schema_version`), accepted until 0.34.0.
LEGACY_SAMPLE_THEME: dict[str, Any] = {
    **{k: v for k, v in SAMPLE_THEME.items() if k not in ("schema_version", "tokens")},
    "tokens": {
        "light": {
            "surface": "#f7f9f8",
            "sidebar": "#eef2f0",
            "accent": "#0b6e4f",
            "accent-hover": "#095a40",
            "accent-strong": "#0b6e4f",
            "focus": "#0b6e4f",
        },
        "dark": {
            "accent": "#1f7a5a",
            "accent-hover": "#18654a",
            "accent-strong": "#5fd3a6",
            "focus": "#5fd3a6",
        },
    },
}


def sample(**overrides: Any) -> dict[str, Any]:
    theme = copy.deepcopy(SAMPLE_THEME)
    theme.update(overrides)
    return theme

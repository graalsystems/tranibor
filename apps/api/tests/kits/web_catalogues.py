"""The console's message catalogues as the server-side tests read them (S63-97, S63-94): a key the server
emits must be in `en.ts` and `fr.ts`."""

from __future__ import annotations

import json
import re
from pathlib import Path

I18N = Path(__file__).resolve().parents[4] / "apps" / "web" / "src" / "lib" / "i18n"


def catalogue(name: str) -> dict[str, str]:
    """`"key": "text"` pairs of the Ask keys of a catalogue (a value may sit on the line after its key)."""
    text = (I18N / name).read_text(encoding="utf-8")
    pairs = re.findall(r'^\s*("ask\.[A-Za-z_.]+"):\s*("(?:[^"\\]|\\.)*"),', text, re.MULTILINE)
    return {json.loads(k): json.loads(v) for k, v in pairs}

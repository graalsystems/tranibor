# SPDX-License-Identifier: Apache-2.0
"""Step labels the person reads in her language (S63-97, ADR 0236 §8, ADR 0241).

`label_of` says each call as a catalogue key plus parameters; the console's two catalogues must hold every key
it can emit, and the English one must say what `label` says (the fallback and the English screen agree).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from tranibor_api.services.conversation_steps import _FAMILY, _KNOWN, PHRASES, label_of

FILLED = {"base": "b", "url": "https://h.org/a", "work_item": "K-1", "project": "p"}
I18N = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "lib" / "i18n"


def _catalogue(name: str) -> dict[str, str]:
    """`"key": "text"` pairs of a catalogue file (a value may sit on the line after its key)."""
    text = (I18N / name).read_text(encoding="utf-8")
    pairs = re.findall(r'^\s*("ask\.[A-Za-z_.]+"):\s*("(?:[^"\\]|\\.)*"),', text, re.MULTILINE)
    return {json.loads(k): json.loads(v) for k, v in pairs}


def _emitted() -> list[tuple[str, dict[str, str]]]:
    """Every label `label_of` can produce: each table entry, doing and done, with and without a result."""
    out = []
    calls = [(name, None) for name in _KNOWN] + [("x", family) for family in _FAMILY]
    for name, family in calls:
        for result in (None, 'title="T"'):
            for title in (None, "T"):
                for arguments in (
                    {},
                    {"base": "b", "url": "https://h.org/a", "work_item": "K-1", "project": "p"},
                ):
                    label = label_of(name, arguments, result, title=title, family=family)
                    out.append((label.key or "", dict(label.params)))
    out += [(label_of("mystery", {}, r, title=t).key or "", {}) for r in (None, "r") for t in (None, "T")]
    return out


@pytest.mark.parametrize("catalogue", ["en.ts", "fr.ts"])
def test_every_key_a_label_can_carry_exists_in_both_catalogues(catalogue: str) -> None:
    held = _catalogue(catalogue)
    missing = sorted(set(PHRASES) - set(held))
    assert not missing, f"{catalogue} lacks the step label keys {missing}"
    for key, params in _emitted():
        assert key in PHRASES, f"label_of emitted {key!r}, which PHRASES does not list"
        if what_key := params.get("what_key"):
            assert what_key in held


def test_label_of_always_emits_a_key() -> None:
    assert all(key for key, _ in _emitted())


def test_the_english_catalogue_says_what_the_label_says() -> None:
    held = _catalogue("en.ts")
    assert {k: held[k] for k in PHRASES} == PHRASES


def test_the_french_messages_keep_the_placeholders_of_the_english_ones() -> None:
    fr = _catalogue("fr.ts")
    for key, english in PHRASES.items():
        assert set(re.findall(r"\{(\w+)\}", fr[key])) == set(re.findall(r"\{(\w+)\}", english)), key


def test_a_label_carries_the_key_and_what_fills_it() -> None:
    done = label_of("get_work_item", {"work_item": "REC-12"}, "ok")
    assert (done.text, done.key, dict(done.params)) == (
        "Read REC-12",
        "ask.step.get_work_item.done",
        {"what": "REC-12"},
    )
    generic = label_of("knowledge_search", {}, None)
    assert dict(generic.params) == {"what": "the documents", "what_key": "ask.step.what.documents"}
    assert label_of("whats_waiting", {}).key == "ask.step.whats_waiting.doing"

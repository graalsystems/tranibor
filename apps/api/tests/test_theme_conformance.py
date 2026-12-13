"""The Python theme implementation gives the design system's verdict on every conformance case.

`theme_conformance/` is copied from `@graalsystems/theme` by `pnpm theme:defaults` (`apps/web`); the verdicts
and the theme hashes were produced by the JavaScript implementation. Same case, same set of violation ids,
same resolved theme (SHA-256 of its canonical JSON). A case that cannot be matched is reported, never skipped.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_api import theme as theme_module

ROOT = Path(__file__).with_name("theme_conformance")
CASES = {p.stem: json.loads(p.read_text("utf-8")) for p in sorted((ROOT / "cases").glob("*.json"))}
VERDICTS: dict[str, list[str]] = json.loads((ROOT / "verdicts.json").read_text("utf-8"))
HASHES: dict[str, str | None] = json.loads((ROOT / "hashes.json").read_text("utf-8"))


def _hash(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _run(case: dict[str, Any]) -> tuple[list[theme_module.Violation], Any]:
    options = case.get("options") or {}
    strict = bool(options.get("strict"))
    prefix = options.get("assetPrefix")
    if case["op"] == "resolve":
        shipped = {**theme_module.shipped_themes(), **copy.deepcopy(case.get("shipped") or {})}
        theme, found = theme_module.resolve(
            copy.deepcopy(case["layers"]), shipped=shipped, strict=strict, asset_prefix=prefix
        )
        return found, theme
    if case["op"] == "validate":
        form = options.get("form", "resolved")
        return theme_module.validate(
            copy.deepcopy(case["theme"]), form=form, asset_prefix=prefix, strict=strict
        ), None
    theme, found = theme_module.normalise_legacy(copy.deepcopy(case["theme"]), case.get("from", "auto"))
    return found, theme


def test_every_case_has_a_verdict_and_there_are_enough_of_them() -> None:
    assert set(CASES) == set(VERDICTS) == set(HASHES)
    assert len(CASES) >= 30


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_verdict_is_the_design_systems(name: str) -> None:
    found, theme = _run(CASES[name])
    assert sorted({v.id for v in found}) == VERDICTS[name]
    expected = HASHES[name]
    if expected is not None:
        assert _hash(theme) == expected

"""S105-10: the console says "My space", never "personal space" (ADR 0348 §12).

A member's space is a place of the product, named *My space* in English and *Mon espace* in French. The
words "personal space" (and their French, "espace personnel") left the console's message catalogues with
S105-10; this guard refuses them back in any catalogue file, in either language and in any case. The other
meanings of "personal" (a personal installation, an agent's personal scope, a personal runner, a lent
subscription that serves "My space only") keep their names: only the phrase that named the space is refused.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
I18N = ROOT / "apps" / "web" / "src" / "lib" / "i18n"

#: The phrases that named a member's space before ADR 0348, in English and French (singular and plural).
REFUSED = re.compile(r"personal\s+spaces?|espaces?\s+personnel(?:le)?s?", re.IGNORECASE)


def catalogues() -> list[pathlib.Path]:
    """Every message catalogue of the console: `messages/*.ts` and the top-level `en.ts` and `fr.ts`."""
    return sorted([*I18N.glob("messages/*.ts"), I18N / "en.ts", I18N / "fr.ts"])


def findings(text: str) -> list[str]:
    return [match.group(0) for match in REFUSED.finditer(text)]


def test_the_catalogues_are_read() -> None:
    files = catalogues()
    assert len(files) >= 20, files
    assert all(path.is_file() for path in files)


def test_no_catalogue_says_personal_space() -> None:
    found = {
        str(path.relative_to(ROOT)): hits
        for path in catalogues()
        if (hits := findings(path.read_text(encoding="utf-8")))
    }
    assert not found, (
        f'The console names a member\'s space "My space" (ADR 0348 §12): {found}. Say "My space" '
        '("Mon espace" in French), or name the other meaning of "personal" you mean.'
    )


def test_the_matcher_sees_both_languages_and_lets_the_other_meanings_pass() -> None:
    assert findings("in your personal space") == ["personal space"]
    assert findings("Personal  Spaces of members") == ["Personal  Spaces"]
    assert findings("dans votre espace personnel") == ["espace personnel"]  # lang: fr-ok
    assert findings("les espaces personnels") == ["espaces personnels"]  # lang: fr-ok
    assert findings("My space only · a personal runner · the personal installation · Mon espace") == []

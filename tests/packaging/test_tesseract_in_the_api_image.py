"""Does the API image carry Tesseract and a language for each search language a base may take? (ADR 0354)

The local OCR model, `local/tesseract`, runs the `tesseract` program in a child process of the API (and of
its workers). Without it, a base with OCR on reads no page and says why in a warning: the image must carry it,
with the languages `knowledge.ocr.languages_for` asks for.

Building the image is the CI's job; these tests read the Dockerfile.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_api.knowledge.language import LANGUAGES
from tranibor_api.knowledge.ocr import languages_for

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "docker/api.Dockerfile"


def _common() -> str:
    text = DOCKERFILE.read_text(encoding="utf-8")
    start = text.index(" AS commun")
    return text[start : text.index("\nFROM ", start)]


def test_the_common_stage_installs_tesseract() -> None:
    assert re.search(r"apt-get install -y --no-install-recommends [^\n]*\\\n\s+tesseract-ocr\b", _common())


def test_every_language_a_base_reads_is_installed() -> None:
    installed = set(re.findall(r"tesseract-ocr-([a-z]{3})\b", _common()))
    wanted = {code for language in LANGUAGES for code in languages_for(language)}
    assert wanted <= installed, f"missing: {sorted(wanted - installed)}"

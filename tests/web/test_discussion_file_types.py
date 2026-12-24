"""S63-70: the console refuses a file at the drop with the API's own rules, so the two must not drift.

`apps/web/src/lib/discussion-files.ts` lists the extensions and the limits the composer refuses by, before
any upload; the API (`knowledge.formats.FORMATS`, `services.discussion_images.IMAGE_EXTENSIONS`,
`services.discussion_files`) is the judge. A format added to the API without the console (or the reverse)
would be refused at the drop, or uploaded for nothing.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_api.config import Settings
from tranibor_api.knowledge.formats import FORMATS, TABLES
from tranibor_api.services import discussion_files

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "apps" / "web" / "src" / "lib" / "discussion-files.ts").read_text(encoding="utf-8")


def test_the_console_lists_the_extensions_the_api_reads() -> None:
    block = re.search(r"DISCUSSION_EXTENSIONS = \[(.*?)\] as const", SOURCE, re.S)
    assert block, "DISCUSSION_EXTENSIONS not found"
    listed = set(re.findall(r'"([a-z0-9]+)"', block.group(1)))
    assert listed == {extension.lstrip(".") for extension in {**FORMATS, **TABLES}}


def test_the_console_states_the_api_limits() -> None:
    size = re.search(r"MAX_FILE_BYTES = (\d+) \* 1024 \* 1024", SOURCE)
    count = re.search(r"MAX_FILES = (\d+)", SOURCE)
    assert size and int(size.group(1)) == Settings.model_fields["discussion_file_max_mib"].default
    assert count and int(count.group(1)) == discussion_files.MAX_FILES


def test_the_console_lists_the_images_the_api_takes() -> None:
    """S63-93: an image the console lets through is one the API re-encodes, and the reverse."""
    from tranibor_api.services.discussion_images import IMAGE_EXTENSIONS

    block = re.search(r"DISCUSSION_IMAGE_EXTENSIONS = \[(.*?)\] as const", SOURCE, re.S)
    assert block, "DISCUSSION_IMAGE_EXTENSIONS not found"
    listed = set(re.findall(r'"([a-z0-9]+)"', block.group(1)))
    assert listed == {extension.lstrip(".") for extension in IMAGE_EXTENSIONS}


def test_every_image_refusal_is_worded_in_english_and_in_french() -> None:
    """S63-93b: an image the API refuses (the WebP ceiling, a bomb, a file that does not decode) says why to
    the person, in their language, from the 422's `code`: the console knows every code the API names, each
    has a sentence in both catalogues, and the limits it quotes are the API's."""
    from tranibor_api.services import discussion_images

    codes = set(discussion_images.IMAGE_REFUSALS)
    source = (ROOT / "apps" / "api" / "src" / "tranibor_api" / "services" / "discussion_images.py").read_text(
        encoding="utf-8"
    )
    raised = set(re.findall(r"ImageRefusedError\(\s*(IMAGE_\w+)", source))
    assert {getattr(discussion_images, name) for name in raised} == codes, "a refusal without its code"
    block = re.search(r"IMAGE_REFUSAL_CODES = \[(.*?)\] as const", SOURCE, re.S)
    assert block, "IMAGE_REFUSAL_CODES not found"
    assert set(re.findall(r'"(\w+)"', block.group(1))) == codes
    for catalogue in ("en.ts", "fr.ts"):
        text = (ROOT / "apps" / "web" / "src" / "lib" / "i18n" / catalogue).read_text(encoding="utf-8")
        assert set(re.findall(r'"ask\.fileRefused\.(\w+)"', text)) == codes, catalogue
    megapixels = re.search(r"MAX_IMAGE_MEGAPIXELS = (\d+);", SOURCE)
    webp = re.search(r"MAX_WEBP_MEGAPIXELS = (\d+);", SOURCE)
    assert megapixels and int(megapixels.group(1)) * 1_000_000 == discussion_images.MAX_PIXELS
    assert webp and int(webp.group(1)) * 1_000_000 == discussion_images.MAX_WEBP_PIXELS

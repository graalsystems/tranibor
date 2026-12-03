"""S63-70: the console refuses a file at the drop with the API's own rules, so the two must not drift.

`apps/web/src/lib/discussion-files.ts` lists the extensions and the limits the composer refuses by, before
any upload; the API (`knowledge.formats.FORMATS`, `services.discussion_images.IMAGE_EXTENSIONS`,
`services.discussion_files`) is the judge. A format added to the API without the console (or the reverse) would
be refused at the drop, or uploaded for nothing.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_api.knowledge.formats import FORMATS
from tranibor_api.services import discussion_files

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "apps" / "web" / "src" / "lib" / "discussion-files.ts").read_text(encoding="utf-8")


def test_the_console_lists_the_extensions_the_api_reads() -> None:
    block = re.search(r"DISCUSSION_EXTENSIONS = \[(.*?)\] as const", SOURCE, re.S)
    assert block, "DISCUSSION_EXTENSIONS not found"
    listed = set(re.findall(r'"([a-z0-9]+)"', block.group(1)))
    assert listed == {extension.lstrip(".") for extension in FORMATS}


def test_the_console_states_the_api_limits() -> None:
    size = re.search(r"MAX_FILE_BYTES = (\d+) \* 1024 \* 1024", SOURCE)
    count = re.search(r"MAX_FILES = (\d+)", SOURCE)
    assert size and int(size.group(1)) * 1024 * 1024 == discussion_files.MAX_FILE_BYTES
    assert count and int(count.group(1)) == discussion_files.MAX_FILES


def test_the_console_lists_the_images_the_api_takes() -> None:
    """S63-93: an image the console lets through is one the API re-encodes; one it refuses, the API refuses."""
    from tranibor_api.services.discussion_images import IMAGE_EXTENSIONS

    block = re.search(r"DISCUSSION_IMAGE_EXTENSIONS = \[(.*?)\] as const", SOURCE, re.S)
    assert block, "DISCUSSION_IMAGE_EXTENSIONS not found"
    listed = set(re.findall(r'"([a-z0-9]+)"', block.group(1)))
    assert listed == {extension.lstrip(".") for extension in IMAGE_EXTENSIONS}

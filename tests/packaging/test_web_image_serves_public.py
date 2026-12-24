"""The console's image holds `public/`: `next start` serves from it the files asked by their own path."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_runtime_stage_copies_the_public_folder() -> None:
    dockerfile = (ROOT / "docker" / "web.Dockerfile").read_text(encoding="utf-8")
    runtime = dockerfile.split(" AS runtime", 1)[1]
    assert re.search(r"^COPY --from=builder .*/apps/web/public \./public$", runtime, re.MULTILINE)
    # What the console asks for by path is there.
    for name in ("sw.js", "manifest.webmanifest"):
        assert (ROOT / "apps" / "web" / "public" / name).is_file()

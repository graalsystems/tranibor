#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The outpost's Docker bundle as the console shows it (OR-1210-outpost-docker, ADR 0280).

    uv run python tools/outpost_bundle.py            # check apps/web/src/lib/outpost-bundle.json
    uv run python tools/outpost_bundle.py --write    # write it from deploy/outpost/

The console's page of an outpost shows `deploy/outpost/compose.yaml` and `tranibor-outpost.service` whole,
for the operator to copy. It reads them from `apps/web/src/lib/outpost-bundle.json`, written here from the two
files with the publishing identity (ADR 0156) replaced by placeholders, which `outpost-install.ts` fills from
`publishing.ts`: the console never spells the identity, and the text it shows is the shipped file's, byte for
byte. `tests/web/test_outpost_install_matches_the_daemon.py` runs the check.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from tranibor_core.publishing import PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[1]
TARGET = ROOT / "apps" / "web" / "src" / "lib" / "outpost-bundle.json"
#: What the console shows, by its key in the JSON.
FILES = {
    "compose": "deploy/outpost/compose.yaml",
    "unit": "deploy/outpost/tranibor-outpost.service",
}
COMMENT = (
    "Written by `tools/outpost_bundle.py --write` from the files of `deploy/outpost/` (ADR 0280): what the "
    "outpost's page shows, the publishing identity replaced by placeholders that `outpost-install.ts` fills "
    "from `publishing.ts`. Do not edit by hand."
)


def placeholders() -> dict[str, str]:
    """Each placeholder and the value of the identity it stands for, longest value first."""
    values = {
        "{{outpost_image}}": PUBLISHING.image_name("outpost"),
        "{{source_repository}}": PUBLISHING.source_repository,
    }
    return dict(sorted(values.items(), key=lambda item: -len(item[1])))


def expected() -> dict[str, str]:
    document = {"$comment": COMMENT}
    for key, relative in FILES.items():
        text = (ROOT / relative).read_text(encoding="utf-8")
        for placeholder, value in placeholders().items():
            text = text.replace(value, placeholder)
        document[key] = text
    return document


def render(document: dict[str, str]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def fill(text: str) -> str:
    """A placeholder text as the console shows it: what `outpost-install.ts` does."""
    for placeholder, value in placeholders().items():
        text = text.replace(placeholder, value)
    return text


def check() -> list[str]:
    """Why the console's copy is not the shipped files; empty when it is."""
    if not TARGET.exists():
        return [f"{TARGET.relative_to(ROOT)} is missing: run `uv run python tools/outpost_bundle.py --write`"]
    if TARGET.read_text(encoding="utf-8") != render(expected()):
        return [
            f"{TARGET.relative_to(ROOT)} differs from deploy/outpost/: run "
            "`uv run python tools/outpost_bundle.py --write`"
        ]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true", help="write the console's copy from deploy/outpost/")
    arguments = parser.parse_args(argv)
    if arguments.write:
        TARGET.write_text(render(expected()), encoding="utf-8")
        return 0
    faults = check()
    for fault in faults:
        print(fault, file=sys.stderr)
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())

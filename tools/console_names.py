#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What the console calls, in its other language, what the documentation names in English (S63-182, ADR 0150).

    python tools/console_names.py --docs docs/site --out .console-names.json

The documentation is in English and names buttons and pages as an English console shows them. A person whose
console is in French does not see those words: the API image (stage `docs` of `docker/api.Dockerfile`) carries
this small file next to the pages, and `docs_read` says after a part of a page what the names in it become.

Read from the console's own catalogues (`apps/web/src/lib/i18n`), so there is no second translation to keep.
Standard library only: the stage that runs it has nothing else.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

CATALOGUES = Path(__file__).resolve().parents[1] / "apps" / "web" / "src" / "lib" / "i18n"
LOCALE = "fr"
#: Longer than any button: a sentence of the console is not a name.
LONGEST = 60
#: One English name has several translations (`Start` a run, `Start` of a period): the most used ones.
VARIANTS = 3
#: `"key": "text"`, the text possibly on a later line, after a comment.
_MESSAGE = re.compile(
    r'^\s*("(?:[^"\\]|\\.)+"):(?:\s|//[^\n]*\n)*("(?:[^"\\]|\\.)*")',
    re.MULTILINE,
)


def catalogue(locale: str, root: Path = CATALOGUES) -> dict[str, str]:
    """Every message of a locale, by key."""
    found: dict[str, str] = {}
    for path in [root / f"{locale}.ts", *sorted((root / "messages").glob(f"*.{locale}.ts"))]:
        for key, text in _MESSAGE.findall(path.read_text(encoding="utf-8")):
            found[json.loads(key)] = json.loads(text)
    return found


def names(documentation: str, root: Path = CATALOGUES) -> dict[str, list[str]]:
    """English name -> what the other console shows, for the documentation's names that differ there."""
    english, other = catalogue("en", root), catalogue(LOCALE, root)
    shown: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for key, name in english.items():
        if key in other and len(name) <= LONGEST and "{" not in name:
            # The menu's own word first: "open **Ask**" is the page, whatever a button of that name says.
            shown[name][other[key]] += 100 if ".nav." in key else 1
    flat = " ".join(documentation.split())
    return {
        name: [text for text, _ in counted.most_common(VARIANTS)]
        for name, counted in sorted(shown.items())
        if set(counted) != {name} and name in flat
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--docs", type=Path, required=True, help="the documentation's directory")
    parser.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    parser.add_argument("--catalogues", type=Path, default=CATALOGUES, help="the console's catalogues")
    args = parser.parse_args()
    pages = "\n".join(p.read_text(encoding="utf-8") for p in sorted(args.docs.rglob("*.md*")))
    found = names(pages, args.catalogues)
    if not found:
        raise SystemExit("no name of the console found in the documentation: did the catalogues move?")
    content = {"language": "French", "names": found}
    args.out.write_text(json.dumps(content, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"{len(found)} names of the console in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

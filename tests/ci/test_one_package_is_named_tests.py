"""`from tests.cluster import ...` finds the repository's own `tests/`, whatever ran before it.

`plugins/vault-transit/tests` had an `__init__.py`, so pytest imported it as the package `tests`. In the whole
suite it came first and hid the root's `tests/`: two files could not be collected. Alone, they passed.
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_no_member_makes_its_tests_folder_a_package() -> None:
    found = [
        str(path.relative_to(ROOT))
        for group in ("packages", "apps", "plugins")
        for path in sorted((ROOT / group).glob("*/tests/__init__.py"))
    ]
    assert not found, f"remove {found}: it takes the name `tests` from the root's folder"

"""S63-88: the console's catalogue says every sentence the server fixes on a proposal.

The server sends each sentence of a proposal's preview and receipt as a stable key and its parameters
(`Phrase`, S63-87), and lists the keys in `action_preview.PHRASES`. The console renders `ask.phrase.<key>`
from its catalogue and falls back on the server's English for a key it does not know: a key the server
adds without its entry would silently stay English for a French reader. This guard reads both sides and
fails for a key missing from either catalogue, and for an entry no key names any more (`empty.*` are the
console's own words for a parameter the server left empty).
"""

from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PREVIEW = ROOT / "apps" / "api" / "src" / "tranibor_api" / "services" / "action_preview.py"
CATALOGUES = {
    "en": ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "en.ts",
    "fr": ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "fr.ts",
}
OWN = {"empty.where", "empty.work_item", "empty.workflow", "empty.project"}


def server_keys() -> set[str]:
    tree = ast.parse(PREVIEW.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "PHRASES"
            and node.value is not None
        ):
            return {str(key) for key in ast.literal_eval(node.value)}
    raise AssertionError("action_preview.PHRASES not found")


def web_keys(path: pathlib.Path) -> set[str]:
    return set(re.findall(r'^\s*"ask\.phrase\.([\w.]+)":', path.read_text(encoding="utf-8"), re.M))


def test_the_server_names_its_keys() -> None:
    assert "title.create_request_in" in server_keys()
    assert "receipt.created" in server_keys()


def test_every_server_key_has_its_sentence_in_each_catalogue() -> None:
    expected = server_keys()
    for name, path in CATALOGUES.items():
        found = web_keys(path)
        assert sorted(expected - found) == [], f"{name}: missing ask.phrase entries"
        assert sorted(found - expected - OWN) == [], f"{name}: ask.phrase entries no server key names"
        assert found >= OWN, f"{name}: the words for an empty parameter"

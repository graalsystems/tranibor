"""#2957: the console's catalogue labels every sign-in row of `GET /platform/identity`.

The server sends each row with a stable `key` and its English `label`; the console renders
`admin.instanceIdentity.row.<key>` from its catalogue and falls back on the API's label for a key it does
not know (a `mcp.oauth.client.<name>` row shares one entry that takes the name). A row the server adds
without its entry would silently stay English for a French reader: this guard builds every row, the
conditional ones included, and fails for a key missing from either catalogue and for an entry no row names.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_api.config import OAuthClient, Settings
from tranibor_api.routers.platform_identity import _rows

ROOT = pathlib.Path(__file__).resolve().parents[2]
MESSAGES = ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "messages"
CATALOGUES = {"en": MESSAGES / "admin.en.ts", "fr": MESSAGES / "admin.fr.ts"}
CLIENT = "mcp.oauth.client."


def server_keys() -> set[str]:
    settings = Settings(
        oidc_issuer="https://sso.example.test/realms/x",
        mcp_oauth_enabled=True,
        mcp_oauth_clients={"cursor": OAuthClient(client_id="cli-id")},
    )
    keys = {row.key for row in _rows(settings)}
    return {"mcp.oauth.client" if key.startswith(CLIENT) else key for key in keys}


def web_keys(path: pathlib.Path) -> set[str]:
    return set(
        re.findall(r'^\s*"admin\.instanceIdentity\.row\.([\w.]+)":', path.read_text(encoding="utf-8"), re.M)
    )


def test_the_server_names_its_rows() -> None:
    keys = server_keys()
    assert {"oidc.issuer", "mcp.oauth.client", "bootstrap.admins"} <= keys


def test_every_row_has_its_label_in_each_catalogue() -> None:
    expected = server_keys()
    for name, path in CATALOGUES.items():
        found = web_keys(path)
        assert sorted(expected - found) == [], f"{name}: missing admin.instanceIdentity.row entries"
        assert sorted(found - expected) == [], f"{name}: entries no sign-in row names"

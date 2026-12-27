# SPDX-License-Identifier: Apache-2.0
"""`http`: a search engine the organisation declares itself (ADR 0386), any that answers JSON over HTTP.

The connector's configuration is the declaration (`engine.Engine`): an address, the names of the parameters,
where the results are. Nothing is known of what such an engine keeps, so every field of its data handling is
unknown until the organisation states it, and a ceiling must name it (`backends: [http/<engine>]`) before a
query leaves: a ceiling that lists no backend opens the shipped ones only.

The address is `https`. An engine the organisation runs in its own network says `internal: true`: plain
`http` is then accepted, and the organisation's outbound proxy, an exit to the internet, is not used.
Firecrawl's cloud is refused here as it is by the `firecrawl` type (ADR 0086).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, ClassVar
from urllib.parse import urlsplit

from tranibor_core.web_search import declared_engine

from .base import SearchError
from .engine import Engine, EngineSearch
from .firecrawl import CLOUD_DOMAIN

ENGINE_NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
#: A parameter or a field of the answer: a name, or names separated by dots for a field.
PARAM_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
_HEADER = re.compile(r"^[A-Za-z0-9-]{1,64}$")
#: Set by the platform or by HTTP itself: a declaration that took one would break the call or lie about it.
_RESERVED_HEADERS = frozenset(
    {"host", "content-length", "content-type", "accept", "user-agent", "connection"}
)
#: The `auth_scheme` that sends the key alone (a form cannot tell an empty field from one left as it was).
NO_SCHEME = "none"
RECENCIES = ("day", "week", "month", "year")


def checked_engine_url(raw: object, *, internal: bool) -> str:
    """The engine's address, or a `SearchError`. No query string: what is sent with every query is in
    `fixed_params`, where a reader sees it, and a key belongs in `api_key`, which is sealed."""
    text = str(raw or "").strip()
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower().rstrip(".")
        _ = parts.port
    except ValueError as bad:
        raise SearchError("http: url is not a valid address") from bad
    if parts.scheme not in {"https", "http"} or not host:
        raise SearchError("http: url must be the https address of the engine, with a host")
    if parts.scheme == "http" and not internal:
        raise SearchError(
            "http: url must be https. One of your own network may use http, with `internal: true`"
        )
    if parts.username or parts.password or parts.fragment or parts.query:
        raise SearchError(
            "http: url holds no credentials, query string or fragment: the key goes in `api_key`, "
            "what is sent with every query in `fixed_params`"
        )
    if host == CLOUD_DOMAIN or host.endswith(f".{CLOUD_DOMAIN}"):
        raise SearchError(f"http: `{host}` is Firecrawl's cloud, which Tranibor refuses (ADR 0086)")
    return text


def _name(config: Mapping[str, Any], key: str, default: str = "", *, pattern: str = PARAM_PATTERN) -> str:
    value = config.get(key)
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise SearchError(f"http: `{key}` is not a usable name")
    return value


def engine_of(config: Mapping[str, Any]) -> Engine:
    """The declaration a connector's configuration holds, or a `SearchError` naming the field."""
    if not re.fullmatch(ENGINE_NAME_PATTERN, str(config.get("engine") or "")):
        raise SearchError("http: `engine` is the engine's name: lower-case letters, digits and hyphens")
    method = str(config.get("method") or "GET")
    if method not in {"GET", "POST"}:
        raise SearchError("http: `method` is GET or POST")
    fixed = config.get("fixed_params") or {}
    if not isinstance(fixed, Mapping) or not all(isinstance(v, str) for v in fixed.values()):
        raise SearchError("http: `fixed_params` maps a parameter to a text")
    recency_param = _name(config, "recency_param")
    values = {r: str(config[f"recency_{r}"]) for r in RECENCIES if config.get(f"recency_{r}")}
    header = str(config.get("auth_header") or "Authorization")
    if not _HEADER.fullmatch(header) or header.lower() in _RESERVED_HEADERS:
        raise SearchError(f"http: the key cannot be sent in the header `{header[:64]}`")
    scheme = str(config.get("auth_scheme") or "Bearer").strip()
    if scheme.lower() == NO_SCHEME:
        scheme = ""
    if scheme and not _HEADER.fullmatch(scheme):
        raise SearchError("http: `auth_scheme` is one word, such as Bearer")
    engine = Engine(
        url=checked_engine_url(config.get("url"), internal=config.get("internal") is True),
        method="POST" if method == "POST" else "GET",
        query_param=_name(config, "query_param", "q"),
        count_param=_name(config, "count_param"),
        fixed_params=dict(fixed),
        recency_param=recency_param,
        recency_values=values,
        auth_header=header,
        auth_scheme=scheme,
        key_required=False,
        results_path=_name(config, "results_path", "results"),
        title_field=_name(config, "title_field", "title"),
        url_field=_name(config, "url_field", "url"),
        snippet_field=_name(config, "snippet_field", "snippet"),
        date_field=_name(config, "date_field"),
        absent_is_empty=False,
    )
    if taken := {engine.query_param, engine.count_param, recency_param} & set(fixed):
        raise SearchError(f"http: `fixed_params` cannot set {sorted(taken)}, which each query sets")
    return engine


class HttpEngineSearch(EngineSearch):
    #: The type's; the instance's is `http/<engine>`, what a ceiling, the ledger and an error say.
    name: ClassVar[str] = "http"

    def __init__(self, *, config: Mapping[str, Any], **kwargs: Any) -> None:
        engine = engine_of(config)
        if config.get("internal") is True:
            self.PROXIED = False  # type: ignore[misc]  # read by the parent when it opens its client
        self.name = declared_engine(str(config["engine"]))  # type: ignore[misc]
        super().__init__(engine=engine, **kwargs)

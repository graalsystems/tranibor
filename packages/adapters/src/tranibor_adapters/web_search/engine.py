# SPDX-License-Identifier: Apache-2.0
"""A search engine as a declaration (ADR 0386): how to ask it, where its answer keeps the results.

Most search engines are one HTTP call that answers JSON. What differs between two of them is data: the
address, the name of the parameters, the header of the key, the path of the results. `Engine` holds that,
and `EngineSearch` is the one piece of code that reads it. A shipped engine is a subclass that carries its
`ENGINE` and nothing else; the `http` type (`http_engine.py`) reads the same fields from a connector's
configuration, so an organisation adds an engine without a release.

A declaration cannot run code, choose the text that is sent, or read anything but the results' title, link,
snippet and date: every guard of `SearchBackend` holds whatever it says.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from .base import MAX_RESULTS, Recency, SearchBackend, SearchError, result, with_site


@dataclass(frozen=True)
class Engine:
    url: str
    method: Literal["GET", "POST"] = "GET"
    #: The parameter that carries the query: of the address for a GET, of the JSON body for a POST.
    query_param: str = "q"
    #: The parameter that carries how many results are wanted; empty: the engine is not told.
    count_param: str = ""
    #: Sent as they are with every query.
    fixed_params: Mapping[str, Any] = field(default_factory=dict)
    #: The parameter that narrows to one host, given as a list; empty: the `site:` operator in the query.
    site_list_param: str = ""
    #: The parameter that narrows by date, and its value for each of `day`, `week`, `month`, `year`.
    #: Empty: the engine cannot, and the answer says so.
    recency_param: str = ""
    recency_values: Mapping[str, str] = field(default_factory=dict)
    #: The header that carries the key, and the word before it (empty: the key alone).
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    key_required: bool = True
    #: Where the list of results is in the answer, names separated by dots; empty: the answer is the list.
    results_path: str = "results"
    title_field: str = "title"
    url_field: str = "url"
    snippet_field: str = "snippet"
    date_field: str = ""
    #: An answer without a list at `results_path` holds no result (`True`: the engine omits it when it found
    #: nothing) or is an answer the declaration does not describe (`False`): an error, never "no result".
    absent_is_empty: bool = True


def _at(body: Any, path: str) -> Any:
    for name in path.split(".") if path else ():
        body = body.get(name) if isinstance(body, dict) else None
    return body


class EngineSearch(SearchBackend):
    """A backend that is its declaration."""

    ENGINE: ClassVar[Engine]

    def __init__(self, *, engine: Engine | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._engine = engine or self.ENGINE

    def filters_by_date(self, recency: Recency) -> bool:
        return bool(self._engine.recency_param and self._engine.recency_values.get(recency))

    async def _search(
        self, query: str, count: int, site: str | None, recency: Recency | None
    ) -> list[dict[str, Any] | None]:
        engine = self._engine
        if engine.key_required:
            self._require_key()
        params: dict[str, Any] = dict(engine.fixed_params)
        params[engine.query_param] = query if engine.site_list_param else with_site(query, site)
        if engine.count_param:
            params[engine.count_param] = min(count, MAX_RESULTS)
        if site and engine.site_list_param:
            params[engine.site_list_param] = [site]
        if recency and self.filters_by_date(recency):
            params[engine.recency_param] = engine.recency_values[recency]
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers[engine.auth_header] = f"{engine.auth_scheme} {self._api_key}".strip()
        sent = {"params": params} if engine.method == "GET" else {"json": params}
        hits = _at(await self._send(engine.method, engine.url, headers=headers, **sent), engine.results_path)
        if not isinstance(hits, list):
            if hits is None and engine.absent_is_empty:
                return []
            raise SearchError(f"{self.name}: the answer holds no list at `{engine.results_path or '(root)'}`")
        return [
            result(
                _at(h, engine.title_field),
                _at(h, engine.url_field),
                _at(h, engine.snippet_field),
                _at(h, engine.date_field) if engine.date_field else None,
            )
            for h in hits
            if isinstance(h, dict)
        ]

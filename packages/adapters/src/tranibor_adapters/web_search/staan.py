# SPDX-License-Identifier: Apache-2.0
"""Staan, a European web index: `GET https://api.staan.ai/v2/search/web`, key as a bearer token.

`site` is the `site:` operator. Staan does not filter by date: `recency` is not sent, and the answer says so.
It answers ten results whatever is asked; the platform keeps what was wanted. `full_content`, which makes
Staan fetch each page, is never asked for: reading goes through `web_fetch` (ADR 0083 §1).

Data handling, read in its privacy policy on 2026-12-27 (`terms_ref`): **every field stays unknown**, because
the document does not settle any of the three for the API.
- Retention: 25 months for the searches typed on its own site; nothing is said of an API query.
- Reuse: not used to train language models, but "to understand usage and improve the service".
- Region: hosted in France, but "a US-based service provider" receives the query for some of the results.
An organisation that accepts this says so in its ceiling, or states its contract in `data_handling`.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, ClassVar

from tranibor_core.web_search import DataHandling

from .base import SearchError
from .engine import Engine, EngineSearch

#: The markets its reference lists (2026-12-27): the language and the country the results are ranked for.
MARKETS = ("fr-fr", "de-de", "en-us", "en-gb", "en-fr", "en-ca", "en-au", "en-in")


class StaanSearch(EngineSearch):
    name: ClassVar[str] = "staan"
    DECLARED: ClassVar[DataHandling] = DataHandling(
        terms_ref="https://staan.ai/privacy-policy (read 2026-12-27)"
    )
    ENGINE: ClassVar[Engine] = Engine(
        url="https://api.staan.ai/v2/search/web",
        fixed_params={"count": 10},
        results_path="web.results",
        date_field="published_date",
    )

    def __init__(self, *, market: str, **kwargs: Any) -> None:
        # Never left to Staan's own default, which is France: the organisation says whom it searches for.
        if market not in MARKETS:
            raise SearchError(f"staan: `market` is required, one of {', '.join(MARKETS)}")
        fixed = {**self.ENGINE.fixed_params, "market": market}
        super().__init__(engine=replace(self.ENGINE, fixed_params=fixed), **kwargs)

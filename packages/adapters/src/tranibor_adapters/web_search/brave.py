# SPDX-License-Identifier: Apache-2.0
"""Brave Search API: `GET https://api.search.brave.com/res/v1/web/search`, key in `X-Subscription-Token`.

`site` is the `site:` operator in the query; `recency` is `freshness` (`pd`, `pw`, `pm`, `py`).

Data handling: **not declared**. What Brave keeps of an API query depends on the plan and its terms,
which this code has not reviewed; every field stays unknown, so a ceiling with a retention cap or
without reuse refuses it until the organisation states its contract (`data_handling`, ADR 0083 §3).
"""

from __future__ import annotations

from typing import ClassVar

from .engine import Engine, EngineSearch


class BraveSearch(EngineSearch):
    name: ClassVar[str] = "brave"
    ENGINE: ClassVar[Engine] = Engine(
        url="https://api.search.brave.com/res/v1/web/search",
        count_param="count",
        recency_param="freshness",
        recency_values={"day": "pd", "week": "pw", "month": "pm", "year": "py"},
        auth_header="X-Subscription-Token",
        auth_scheme="",
        results_path="web.results",
        snippet_field="description",
        date_field="page_age",
    )

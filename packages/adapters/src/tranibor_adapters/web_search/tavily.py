# SPDX-License-Identifier: Apache-2.0
"""Tavily: `POST https://api.tavily.com/search`, key as a bearer token.

`site` is `include_domains`; `recency` is `time_range`. The page content Tavily can return
(`include_raw_content`) is never asked for: search returns links and snippets, reading goes through
`web_fetch` (ADR 0083 §1).

Data handling: **not declared** (not reviewed against Tavily's terms): every field stays unknown until
the organisation states its contract.
"""

from __future__ import annotations

from typing import ClassVar

from .engine import Engine, EngineSearch


class TavilySearch(EngineSearch):
    name: ClassVar[str] = "tavily"
    ENGINE: ClassVar[Engine] = Engine(
        url="https://api.tavily.com/search",
        method="POST",
        query_param="query",
        count_param="max_results",
        fixed_params={
            "search_depth": "basic",
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        },
        site_list_param="include_domains",
        recency_param="time_range",
        recency_values={"day": "day", "week": "week", "month": "month", "year": "year"},
        snippet_field="content",
        date_field="published_date",
    )

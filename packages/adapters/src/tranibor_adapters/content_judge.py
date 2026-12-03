# SPDX-License-Identifier: Apache-2.0
"""The judge of moderation and denied topics, behind an HTTP service the deployment provides (ADR 0257 §7).

No `guard`-tier model is shipped: the weights live in a service the organisation runs (a small model
behind a thin API). The shape called: `POST <path>` with
`{"text": ..., "categories": [...], "threshold": 0.7, "topics": [...]}`, answered with
`{"categories": [{"name": "hate", "score": 0.91}], "topics": ["pricing"]}`. A category counts when its
score reaches the threshold; a topic counts when listed. Anything else is `JudgeUnavailable`.

The URL is the deployment's (`TRANIBOR_CONTENT_JUDGE_URL`), never a project's or an agent's.
"""

from __future__ import annotations

from typing import Any

import httpx
from tranibor_core.content_guard import JudgeUnavailable, Verdict

DEFAULT_PATH = "/judge"
DEFAULT_TIMEOUT_S = 8.0
#: What is sent of a long text: the judge is a small model, and a verdict on the first part is still one.
MAX_CHARS = 8000


class HttpContentJudge:
    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        path: str = DEFAULT_PATH,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/" + path.lstrip("/")
        self._token = token
        self._timeout_s = timeout_s
        self._client = client

    def __repr__(self) -> str:  # never the token
        return f"HttpContentJudge({self._url})"

    async def judge(
        self, text: str, *, categories: list[str], threshold: float, topics: list[str]
    ) -> Verdict:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        payload = {
            "text": text[:MAX_CHARS],
            "categories": categories,
            "threshold": threshold,
            "topics": topics,
        }
        owned = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout_s)
        try:
            response = await client.post(self._url, json=payload, headers=headers)
            response.raise_for_status()
            body: Any = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise JudgeUnavailable(f"content judge call failed ({type(exc).__name__})") from exc
        finally:
            if owned:
                await client.aclose()
        return _verdict_of(body, categories, threshold, topics)


def _verdict_of(body: Any, categories: list[str], threshold: float, topics: list[str]) -> Verdict:
    if not isinstance(body, dict) or not isinstance(body.get("categories", []), list):
        raise JudgeUnavailable("content judge answered something other than a verdict")
    hit: list[str] = []
    for entry in body.get("categories", []):
        name, score = (entry.get("name"), entry.get("score")) if isinstance(entry, dict) else (None, None)
        if not isinstance(name, str) or not isinstance(score, int | float) or isinstance(score, bool):
            raise JudgeUnavailable("content judge answered a category without a name and a score")
        if name in categories and score >= threshold:
            hit.append(name)
    about = body.get("topics", [])
    if not isinstance(about, list):
        raise JudgeUnavailable("content judge answered topics that are not a list")
    return Verdict(
        categories=tuple(dict.fromkeys(hit)), topics=tuple(t for t in dict.fromkeys(about) if t in topics)
    )

# SPDX-License-Identifier: Apache-2.0
"""A scriptable content judge (ADR 0005, ADR 0257 §7): the fake of `ContentJudge`.

A text holding a phrase the test gave it is moderated in that category, or is about that topic; or the
fake fails as a service that is down would. It records what it was asked.
"""

from __future__ import annotations

from tranibor_core.content_guard import JudgeUnavailable, Verdict


class FakeContentJudge:
    def __init__(
        self,
        categories: dict[str, str] | None = None,
        topics: dict[str, str] | None = None,
        *,
        down: bool = False,
    ) -> None:
        #: lower-case phrase -> the moderation category / the topic it stands for.
        self.categories = {k.lower(): v for k, v in (categories or {}).items()}
        self.topics = {k.lower(): v for k, v in (topics or {}).items()}
        self.down = down
        self.calls: list[str] = []

    async def judge(
        self, text: str, *, categories: list[str], threshold: float, topics: list[str]
    ) -> Verdict:
        self.calls.append(text)
        if self.down:
            raise JudgeUnavailable("fake content judge is down")
        low = text.lower()
        return Verdict(
            categories=tuple(
                dict.fromkeys(c for p, c in self.categories.items() if p in low and c in categories)
            ),
            topics=tuple(dict.fromkeys(t for p, t in self.topics.items() if p in low and t in topics)),
        )

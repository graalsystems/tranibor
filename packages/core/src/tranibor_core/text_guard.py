# SPDX-License-Identifier: Apache-2.0
"""What the platform masks itself in what it hands to a model whose calls do not cross the gateway (ADR 0307).

The gateway masks secrets and personal data in what a key's calls carry (ADR 0084, ADR 0257 §7). A discussion
answered on its person's own AI account crosses no gateway: the platform, which hands that model everything it
reads, runs the same detectors on it first. Apart from `llm_guardrail`, which the gateway loads as one file.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .llm_guardrail import mask, mask_pii


@dataclass(frozen=True, slots=True)
class TextGuard:
    secrets: bool = False
    #: The types of personal data masked.
    pii: tuple[str, ...] = ()

    def text(self, value: str) -> str:
        if self.secrets:
            value, _ = mask(value)
        if self.pii:
            value, _ = mask_pii(value, self.pii)
        return value

    def document(self, value: Any) -> Any:
        """Every string of a JSON document, its keys left as they are."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.document(item) for item in value]
        if isinstance(value, dict):
            return {key: self.document(item) for key, item in value.items()}
        return value

    def stored(self) -> dict[str, Any]:
        return {"secrets": self.secrets, "pii": list(self.pii)}

    @classmethod
    def read(cls, stored: Any) -> TextGuard:
        """What `stored` wrote; anything else masks secrets, so that a lost setting never unmasks one."""
        if not isinstance(stored, Mapping):
            return cls(secrets=True)
        return cls(bool(stored.get("secrets", True)), tuple(str(t) for t in stored.get("pii") or ()))


__all__ = ["TextGuard"]

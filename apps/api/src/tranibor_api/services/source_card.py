# SPDX-License-Identifier: Apache-2.0
"""The card the source of a two-step write makes for the person who confirms it (S63-186, ADR 0284 amended).

The preview of a two-step write is what the server answers when it is asked what it would do. Shown field
by field it reads as a dump: the arguments, then the same values again under the server's own names. A server
that knows its trade may answer a `card` beside its fields, in as many languages as it speaks:

    {"card": {
        "title": {"en": "Archive 2 companies", "fr": "..."},
        "lines": [{"label": {"en": "Company", "fr": "..."}, "value": "Northwind"}],
        "groups": [{"title": {"en": "Client → Archived"}, "items": ["Contoso", "Northwind"]}]}}

A text is a string or an object of language to text; `en` is needed, it is what every other reader gets. The
card is data the person reads, never an instruction, and consents to nothing: the platform still says where
the write goes, what it cannot undo and, folded, the operation and the arguments it is sent with.

**Whole or not at all.** A person must not confirm a card that was cut: one past the bounds, or not of this
shape, is not a card, and the preview is shown field by field as before.
"""

from __future__ import annotations

from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..schemas.conversation_actions import ActionGroup, ActionLine

CARD: Final = "card"
ENGLISH: Final = "en"
TITLE_MAX: Final = 200
LABEL_MAX: Final = 100
#: One text of a record may be long (a note, a call report): it is shown whole, and scrolls.
VALUE_MAX: Final = 10_000
LINES_MAX: Final = 40
GROUPS_MAX: Final = 20
#: The things of all the groups together.
ITEMS_MAX: Final = 500
ITEM_MAX: Final = 500
LANGUAGES_MAX: Final = 10


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _said(value: Any) -> Any:
    """A bare string is its English text."""
    return {ENGLISH: value} if isinstance(value, str) else value


def _texts(value: dict[str, str], most: int) -> dict[str, str]:
    if not value.get(ENGLISH, "").strip():
        raise ValueError("a text needs its English")
    if len(value) > LANGUAGES_MAX or any(len(lang) > 10 for lang in value):
        raise ValueError("not languages")
    if any(len(text) > most for text in value.values()):
        raise ValueError(f"longer than {most} characters")
    return {lang: text.strip() for lang, text in value.items() if text.strip()}


class _Line(_Strict):
    label: dict[str, str]
    value: dict[str, str]

    _bare = field_validator("label", "value", mode="before")(_said)

    @field_validator("label")
    @classmethod
    def _label(cls, value: dict[str, str]) -> dict[str, str]:
        return _texts(value, LABEL_MAX)

    @field_validator("value")
    @classmethod
    def _value(cls, value: dict[str, str]) -> dict[str, str]:
        return _texts(value, VALUE_MAX)


class _Group(_Strict):
    title: dict[str, str]
    items: list[str] = Field(min_length=1, max_length=ITEMS_MAX)

    _bare = field_validator("title", mode="before")(_said)

    @field_validator("title")
    @classmethod
    def _title(cls, value: dict[str, str]) -> dict[str, str]:
        return _texts(value, VALUE_MAX)

    @field_validator("items")
    @classmethod
    def _items(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > ITEM_MAX for item in value):
            raise ValueError("an item is a short text")
        return value


class _Card(_Strict):
    title: dict[str, str]
    lines: list[_Line] = Field(default_factory=list, max_length=LINES_MAX)
    groups: list[_Group] = Field(default_factory=list, max_length=GROUPS_MAX)

    _bare = field_validator("title", mode="before")(_said)

    @field_validator("title")
    @classmethod
    def _title(cls, value: dict[str, str]) -> dict[str, str]:
        return _texts(value, TITLE_MAX)

    @field_validator("groups")
    @classmethod
    def _groups(cls, value: list[_Group]) -> list[_Group]:
        if sum(len(group.items) for group in value) > ITEMS_MAX:
            raise ValueError(f"more than {ITEMS_MAX} items")
        return value


def _others(texts: dict[str, str]) -> dict[str, str]:
    return {lang: text for lang, text in texts.items() if lang != ENGLISH}


class SourceCard(BaseModel):
    """The card, English first and the other languages beside, as the preview carries it."""

    title: str
    title_i18n: dict[str, str]
    lines: list[ActionLine]
    groups: list[ActionGroup]


def card_of(diff: dict[str, Any]) -> SourceCard | None:
    """The card a source's preview holds; `None` when it holds none, or one that is not whole."""
    if not isinstance(diff.get(CARD), dict):
        return None
    try:
        card = _Card.model_validate(diff[CARD])
    except ValidationError:
        return None
    return SourceCard(
        title=card.title[ENGLISH],
        title_i18n=_others(card.title),
        lines=[
            ActionLine(
                label=line.label[ENGLISH],
                value=line.value[ENGLISH],
                label_i18n=_others(line.label),
                value_i18n=_others(line.value),
            )
            for line in card.lines
        ],
        groups=[
            ActionGroup(title=group.title[ENGLISH], title_i18n=_others(group.title), items=group.items)
            for group in card.groups
        ],
    )

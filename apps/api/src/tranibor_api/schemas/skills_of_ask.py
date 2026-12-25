# SPDX-License-Identifier: Apache-2.0
"""The skills of a project and of a person, and those a discussion may use (ADR 0362)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from .agents import SkillVersionDto
from .base import Dto, PageMeta

SkillScope = Literal["personal", "project", "org"]
#: Whose a skill kept apart from the organisation's library is (ADR 0362 §2).
ScopedSkillScope = Literal["personal", "project"]
SkillShareStatus = Literal["pending", "accepted", "refused", "withdrawn"]


class UsableSkillQuery(Dto):
    """What `/` looks for, in the body: what is typed never goes in an address (ADR 0266)."""

    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=200)
    project: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=20, ge=1, le=50)


class UsableSkill(Dto):
    #: The `ref` of a mention of kind `skill`.
    id: str
    name: str
    description: str | None = None
    scope: SkillScope
    project: str | None = None
    version: int


class UsableSkillGroup(Dto):
    scope: SkillScope
    items: list[UsableSkill]
    more: bool = False


class UsableSkills(Dto):
    groups: list[UsableSkillGroup] = Field(default_factory=list)


class AskSkillSwitches(Dto):
    model_config = ConfigDict(extra="forbid")

    #: Projects and people may have skills of their own.
    own_skills: bool
    #: Ask may pick a skill by itself; off, only one the person names is used.
    automatic: bool


class AskSkillSettings(Dto):
    own_skills: bool
    automatic: bool
    #: To an administrator only: how many exist, never whose nor what.
    personal_count: int | None = None
    project_count: int | None = None


class SkillShareAsk(Dto):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["org", "project"]
    project: str | None = Field(default=None, min_length=1, max_length=200)
    message: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _project_of_a_project(self) -> SkillShareAsk:
        if (self.scope == "project") != (self.project is not None):
            raise ValueError("`project` goes with `scope: project`, and only with it")
        return self


class SkillShareDecision(Dto):
    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "refused", "withdrawn"]
    #: Said to whoever asked; required to refuse.
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _refused_with_a_reason(self) -> SkillShareDecision:
        if self.status == "refused" and not (self.reason or "").strip():
            raise ValueError("refusing needs a `reason`")
        return self


class SkillShareRequestDto(Dto):
    id: str
    skill_id: str | None = None
    skill_name: str
    version: int
    scope: Literal["org", "project"]
    project: str | None = None
    #: A name, never an address.
    asked_by: str | None = None
    message: str | None = None
    status: SkillShareStatus
    asked_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    reason: str | None = None
    may_decide: bool
    #: On the read of one request.
    files: dict[str, str] | None = None


class SkillShareRequestPage(Dto):
    items: list[SkillShareRequestDto]
    meta: PageMeta


class ScopedSkillDto(Dto):
    id: str
    name: str
    description: str | None = None
    scope: ScopedSkillScope
    project: str | None = None
    status: Literal["active", "archived"]
    latest_version: int
    may_edit: bool
    updated_at: datetime | None = None
    #: On the read of one skill, newest first, without their files.
    versions: list[SkillVersionDto] | None = None
    #: The pending request, to whoever may edit the skill.
    share_request: SkillShareRequestDto | None = None


class ScopedSkillPage(Dto):
    items: list[ScopedSkillDto]
    meta: PageMeta


class ScopedSkillCreate(Dto):
    model_config = ConfigDict(extra="forbid")

    scope: ScopedSkillScope
    project: str | None = Field(default=None, min_length=1, max_length=200)
    #: Relative path -> text; `SKILL.md` at least.
    files: dict[str, str]

    @model_validator(mode="after")
    def _project_of_a_project(self) -> ScopedSkillCreate:
        if (self.scope == "project") != (self.project is not None):
            raise ValueError("`project` goes with `scope: project`, and only with it")
        return self


class ScopedSkillUpdate(Dto):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "archived"]

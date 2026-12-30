# SPDX-License-Identifier: Apache-2.0
"""A work item's change set (ADR 0275 §5): one change request per repository it changed."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin

#: The states a member of a change set is in; `partially_merged` is the set's, never a member's.
CHANGE_REQUEST_STATES = ("open", "merged", "closed")


class ChangeRequest(Base, PkMixin, TimestampMixin):
    """One pull request of a work item's change set (ADR 0275 §5), committed as soon as it opens.

    One row per `(work_item_id, repository)`: a replay finds it and opens nothing twice (ADR 0008). A
    webhook matches an event's `(repo_path, branch)` against it before the `<repo>#<n>` fallback (ADR 0275
    §9). `repository` is the name in the project, `repo_path` the forge's `owner/name`, lower-cased."""

    __tablename__ = "change_requests"
    __table_args__ = (
        UniqueConstraint("work_item_id", "repository", name="uq_change_requests_work_item_repository"),
        Index("ix_change_requests_repo_path_branch", "repo_path", "branch"),
        # A stray state would fail every page that reads the change set: the database refuses it.
        CheckConstraint("state IN ('open', 'merged', 'closed')", name="state"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    repository: Mapped[str] = mapped_column(String(200))
    repo_path: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(500))
    branch: Mapped[str] = mapped_column(String(255))
    head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="open")
    merged_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: When the platform learnt that it merged; null for one merged before this was kept (ADR 0390 §3).
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: What it changed, as paths of its repository: the source control's diff at the work item's last step
    #: before the merge, kept here because a run's result is compacted. Null when no diff was read.
    changed_paths: Mapped[list[str] | None] = mapped_column(Json, nullable=True)

# SPDX-License-Identifier: Apache-2.0
"""A file of a project's repository, `project:path` (ADR 0300): read by who was added to the project, through
the project's own connector. Listed only inside a project; naming one asks the connector nothing."""

from __future__ import annotations

from ...db.models import Project
from ...logging import get_logger
from .. import conversation_code
from ..global_search import readable_projects
from .base import DESCRIBED_MAX, Asker, Named, Query

log = get_logger(__name__)


def _named(project: str, path: str) -> Named:
    return Named("file", f"{project}:{path}", path, detail=project, project=project)


class _Files:
    kind = "file"
    inside = frozenset({"project"})
    reader = "platform_read_code"

    async def offered(self, who: Asker) -> bool:
        """Whether the person may read the code of a project that has a source control."""
        return await conversation_code.any_code(who.session, who.principal, who.organisation.slug)

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        within = query.within
        if within is None or within.kind != "project":
            return [], False
        project: Project = within.row
        try:
            paths = await conversation_code.find_paths(
                who.session, who.principal, who.organisation.slug, project, query.words
            )
        except Exception as error:  # a connector that does not answer is an empty group, never a failure
            log.warning("mentionables.code_unread", project=project.id, error=type(error).__name__)
            return [], False
        return [_named(project.slug, p) for p in paths[: query.limit]], len(paths) > query.limit

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        """The person reads the code of the project, it has a repository connected and `path` is one a
        repository could hold. Whether the file is there is found when it is read."""
        slug, _, path = ref.partition(":")
        projects = readable_projects(who.principal, who.organisation).where(Project.slug == slug)
        project = (await who.session.execute(projects)).scalar_one_or_none()
        if project is None or not conversation_code.may_read_code(
            who.principal, who.organisation.slug, project.slug
        ):
            return None
        if not conversation_code.is_path(path) or not await conversation_code.connected(who.session, project):
            return None
        return _named(project.slug, path)

    async def describe(self, who: Asker, named: Named) -> str:
        return f"`{named.title}` of project {named.project}: read it with platform_read_code"[:DESCRIBED_MAX]


KIND = _Files()

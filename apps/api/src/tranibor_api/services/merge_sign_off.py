# SPDX-License-Identifier: Apache-2.0
"""The merge commit carries the sign-off of the person who approved it (ADR TRANIBOR-3).

Three things live here, none of them knowing a forge's wire:

- the rule that says which decision is the approval of a merge (`guards_the_merge`);
- the approve-time binding: when such a decision is posted on a repository whose option is on, the pull
  request's head is read from the forge and kept on the request's `decision` with who decided
  (`merge_approval_record`); the merge compares it with the commit it names;
- the builder of the `Signed-off-by` lines from the people whose approval is bound to that commit
  (`approvers_at`, `build_trailers`, `compose_message`), which the software-delivery plugin's `enqueue_merge`
  calls. Only the identity a person declared is ever published: never the account's e-mail or display name.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.project_repository import with_project_repository
from tranibor_contracts import Workflow
from tranibor_contracts.workflow import transition_effect

from ..db.models import ChangeRequest, Connector, HumanRequest, Project, User, WorkItem
from ..errors import ApiError, unprocessable
from ..rbac import Principal

#: The most people a merge commit is signed off by: past that, the step refuses rather than write a wall.
MAX_APPROVERS: Final = 10
NAME_MAX: Final = 200
EMAIL_MAX: Final = 254
#: Where a person declares the identity, named in every refusal.
PROFILE_PAGE: Final = "your profile page (Profile → Git identity, `PUT /me/git-identity`)"

#: Keys this module writes on a request's `decision` (free JSON).
APPROVED_COMMITS: Final = "approved_commits"
APPROVER_USER_ID: Final = "approver_user_id"
APPROVER_IS_SERVICE: Final = "approver_is_service"

_EMAIL = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def bad_request(detail: str) -> ApiError:
    return ApiError(400, "Bad request", detail)


class SignOffRefusedError(Exception):
    """The merge cannot be signed off as asked: nothing is merged and a retry changes nothing."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ───────────────────────── the identity a person declares ─────────────────────────


def _clean(value: str) -> bool:
    """No newline, `<`, `>` or control, format, separator character: what would let a declared value forge
    a trailer or break out of the angle brackets."""
    return not any(
        ch in "<>" or unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in {"Zl", "Zp"}
        for ch in value
    )


def identity_problem(name: str | None, email: str | None) -> str | None:
    """Why `name` and `email` cannot be a Git identity, or `None` when they can."""
    if not name or not name.strip() or not email or not email.strip():
        return "a Git identity is a name and an e-mail address"
    if name != name.strip() or email != email.strip():
        return "the name and the e-mail address carry no leading or trailing space"
    if len(name) > NAME_MAX or len(email) > EMAIL_MAX:
        return f"the name is at most {NAME_MAX} characters and the e-mail address at most {EMAIL_MAX}"
    if not _clean(name) or not _clean(email):
        return "the name and the e-mail address contain no newline, `<`, `>` or control character"
    if not _EMAIL.match(email):
        return "the e-mail address is not one"
    return None


def trailer(name: str, email: str) -> str:
    return f"Signed-off-by: {name} <{email}>"


@dataclass(frozen=True, slots=True)
class Approver:
    """A person whose approval is bound to the commit, with the identity they declared (None: none)."""

    user_id: str
    account: str
    name: str | None
    email: str | None
    decided_at: datetime | None = None


def build_trailers(approvers: Sequence[Approver]) -> list[str]:
    """One `Signed-off-by` line per approver, in the order given, a repeated identity once.

    Refuses (`SignOffRefusedError`) an approver without a valid declared identity, naming the person and
    the place to declare it, and a merge past `MAX_APPROVERS` people."""
    lines: list[str] = []
    for approver in approvers:
        if not approver.name or not approver.email:
            raise SignOffRefusedError(
                f"{approver.account} approved this merge but declared no Git identity: they declare it on "
                f"{PROFILE_PAGE}, then approve again"
            )
        problem = identity_problem(approver.name, approver.email)
        if problem is not None:
            raise SignOffRefusedError(
                f"the Git identity {approver.account} declared cannot be signed off ({problem}): "
                f"they correct it on {PROFILE_PAGE}"
            )
        line = trailer(approver.name, approver.email)
        if line not in lines:
            lines.append(line)
    if len(lines) > MAX_APPROVERS:
        raise SignOffRefusedError(
            f"{len(lines)} people approved this merge: at most {MAX_APPROVERS} sign a merge commit off"
        )
    return lines


def compose_message(headline: str, body: str, trailers: Sequence[str]) -> str:
    """The message the forge would write (headline, then its body), a blank line, the sign-off lines."""
    parts = [headline.rstrip()]
    if body.strip():
        parts.append(body.strip())
    parts.append("\n".join(trailers))
    return "\n\n".join(parts)


# ───────────────────────── which decision approves a merge ─────────────────────────


def guards_the_merge(workflow: Workflow, transition_id: str | None) -> bool:
    """Whether taking `transition_id` leads directly into a state a `does: merge_pr` transition leaves: the
    approval of the merge, wherever it is asked as an approval or as a task. A decision anywhere else (the
    specification, the plan, a deployment) is not."""
    if not transition_id:
        return False
    taken = next((t for t in workflow.transitions if t.id == transition_id), None)
    if taken is None:
        return False
    return any(t.from_ == taken.to and transition_effect(t) == "merge_pr" for t in workflow.transitions)


# ───────────────────────── the repositories of a work item's pull requests ─────────────────────────


def repo_slug(url: str) -> str:
    """`https://github.com/acme/billing.git` → `acme/billing`."""
    trimmed = url.removesuffix(".git").rstrip("/")
    parts = trimmed.split("/")
    return "/".join(parts[-2:]) if len(parts) >= 2 else trimmed


def pull_requests_of(item: WorkItem, rows: Sequence[ChangeRequest]) -> dict[str, int]:
    """`{owner/name: pull request number}` of the work item: its change set, else its one pull request."""
    found = {repo_slug(r.url): r.pr_number for r in rows if r.pr_number is not None and r.pr_url}
    if found:
        return found
    url = item.pr_url or ""
    head, _, number = url.rstrip("/").rpartition("/")
    kind = head.rsplit("/", 1)[-1]
    if not number.isdigit() or kind not in {"pull", "pulls"}:
        return {}
    return {repo_slug(head.rsplit("/", 1)[0]): int(number)}


async def _scm_row(session: AsyncSession, project: Project) -> Connector | None:
    return (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == "scm")
        )
    ).scalar_one_or_none()


async def option_on(session: AsyncSession, project: Project) -> bool:
    """Whether the project's source control signs its merges off (`sign_off_merge`, off unless set)."""
    row = await _scm_row(session, project)
    if row is None:
        return False
    used = with_project_repository(row.kind, row.type, row.config, project.config)
    return bool(used.get("sign_off_merge"))


async def scm_for_repository(session: AsyncSession, project: Project, repository: str) -> Any:
    """The project's source control adapter for `repository`, built as a run builds it."""
    from .connector_health import adapter_of

    row = await _scm_row(session, project)
    if row is None:
        raise SignOffRefusedError("the project has no source control connected")
    used = with_project_repository(row.kind, row.type, row.config, project.config)
    if row.type == "github":
        used = {**used, "repo": repository}
    return await adapter_of(session, project, row, used)


# ───────────────────────── approve time ─────────────────────────


@dataclass(frozen=True, slots=True)
class Certification:
    """What approving certifies: the repositories whose pull request the merge signs off, and the identity."""

    repositories: list[str]
    name: str | None
    email: str | None


async def certification_of(
    session: AsyncSession, project: Project, item: WorkItem, principal: Principal
) -> Certification | None:
    """What the caller certifies by approving this merge, `None` when the option is off."""
    if not await option_on(session, project):
        return None
    rows = list(
        (await session.execute(select(ChangeRequest).where(ChangeRequest.work_item_id == item.id))).scalars()
    )
    user = await session.get(User, principal.user_id)
    return Certification(
        repositories=sorted(pull_requests_of(item, rows)),
        name=user.git_name if user else None,
        email=user.git_email if user else None,
    )


async def merge_approval_record(
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    principal: Principal,
    *,
    approves: bool,
    met_alone: Sequence[str] = (),
) -> dict[str, Any]:
    """What a decision on a request that guards the merge adds to the request's `decision`.

    Nothing with the option off (no forge read, today's decision). With it on: a rejection marks who withdrew;
    an approval by a person records who and the head each pull request is at, and is refused (422) when the
    person declared no Git identity or the head cannot be read. An approval by a rule or a service account is
    marked as such and signs nothing."""
    if not await option_on(session, project):
        return {}
    if not approves:
        return {APPROVER_USER_ID: principal.user_id}
    user = await session.get(User, principal.user_id)
    service = bool(met_alone) or principal.kind != "user" or user is None or user.is_service
    if service:
        return {APPROVER_USER_ID: principal.user_id, APPROVER_IS_SERVICE: True, APPROVED_COMMITS: {}}
    assert user is not None
    problem = identity_problem(user.git_name, user.git_email)
    if user.git_name is None or user.git_email is None:
        raise unprocessable(
            "this repository's merge is signed off by whoever approves it (DCO): declare your Git "
            f"identity on {PROFILE_PAGE} first"
        )
    if problem is not None:
        raise unprocessable(
            f"your declared Git identity cannot be signed off ({problem}): correct it on {PROFILE_PAGE}"
        )
    rows = list(
        (await session.execute(select(ChangeRequest).where(ChangeRequest.work_item_id == item.id))).scalars()
    )
    pulls = pull_requests_of(item, rows)
    if not pulls:
        raise unprocessable("the work item has no pull request whose head this approval could be bound to")
    from tranibor_core.domain import PrRef

    heads: dict[str, str] = {}
    for repository, number in sorted(pulls.items()):
        try:
            scm = await scm_for_repository(session, project, repository)
            sha = (await scm.get_pr(PrRef(repo=repository, number=number))).head_sha
        except ApiError:
            raise
        except Exception as error:
            raise unprocessable(
                f"the head of the pull request on {repository} could not be read ({str(error)[:200]}): "
                "an approval that signs nothing is refused, try again"
            ) from error
        if not sha:
            raise unprocessable(f"the forge gives the pull request on {repository} no head commit")
        heads[repository] = sha
    return {APPROVER_USER_ID: user.id, APPROVER_IS_SERVICE: False, APPROVED_COMMITS: heads}


async def decision_on_the_merge(
    session: AsyncSession,
    workflow: Workflow,
    project: Project,
    item: WorkItem,
    principal: Principal,
    taken: str | None,
    kind: str,
    met_alone: Sequence[str],
) -> dict[str, Any]:
    """What `post_decision` adds to the request's `decision` when the decision takes a transition that guards
    the merge (`approve`, `complete`, or the `reject` that withdraws): see `merge_approval_record`. Nothing
    for any other decision."""
    if kind not in {"approve", "complete", "reject"} or not guards_the_merge(workflow, taken):
        return {}
    return await merge_approval_record(
        session, project, item, principal, approves=kind != "reject", met_alone=met_alone
    )


# ───────────────────────── merge time ─────────────────────────


async def approvers_at(session: AsyncSession, item: WorkItem, repository: str, sha: str) -> list[Approver]:
    """The people whose approval of this merge is bound to `sha` on `repository`, in order of approval.

    The latest decision of a person counts: a rejection after their approval withdraws them. An approval bound
    to another commit is not one; a rule or a service account is none; whoever opened the work item is read
    nowhere. Their declared identity is read now, by user id."""
    rows = (
        (await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == item.id)))
        .scalars()
        .all()
    )
    latest: dict[str, tuple[datetime, dict[str, Any]]] = {}
    for row in rows:
        decision = row.decision or {}
        user_id = decision.get(APPROVER_USER_ID)
        if not isinstance(user_id, str) or row.decided_at is None:
            continue
        if user_id not in latest or latest[user_id][0] < row.decided_at:
            latest[user_id] = (row.decided_at, decision)
    approvers: list[Approver] = []
    for user_id, (decided_at, decision) in sorted(latest.items(), key=lambda kv: kv[1][0]):
        if not decision.get("approved") or decision.get(APPROVER_IS_SERVICE):
            continue
        if (decision.get(APPROVED_COMMITS) or {}).get(repository) != sha:
            continue
        user = await session.get(User, user_id)
        if user is None or user.is_service:
            continue
        approvers.append(Approver(user_id, user.email, user.git_name, user.git_email, decided_at))
    if not approvers:
        raise SignOffRefusedError(
            f"no person approved this merge at {sha[:12]} on {repository}: a person must approve the pull "
            "request at the commit that is merged (an approval of an earlier commit, or by a rule, "
            "does not sign)"
        )
    return approvers


async def sign_off_lines(session: AsyncSession, item: WorkItem, repository: str, sha: str) -> list[str]:
    """The `Signed-off-by` lines of the merge of `repository` at `sha`, or `SignOffRefusedError`."""
    return build_trailers(await approvers_at(session, item, repository, sha))


__all__ = [
    "APPROVED_COMMITS",
    "MAX_APPROVERS",
    "Approver",
    "Certification",
    "SignOffRefusedError",
    "approvers_at",
    "build_trailers",
    "certification_of",
    "compose_message",
    "decision_on_the_merge",
    "guards_the_merge",
    "identity_problem",
    "merge_approval_record",
    "option_on",
    "sign_off_lines",
    "trailer",
]

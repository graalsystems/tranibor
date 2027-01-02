# SPDX-License-Identifier: Apache-2.0
"""What a source control, a continuous integration and a continuous deployment connector do (ADR 0181,
round D): the protocols the `scm`, `ci` and `cd` slots' adapters implement. They left
`tranibor_adapters.base` with the types."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, Protocol, runtime_checkable

from tranibor_contracts import InboundEvent
from tranibor_core.domain import (
    Change,
    CiStatus,
    DiffSummary,
    Health,
    PromotionRef,
    PrRef,
    PrState,
    RolloutState,
    Window,
)

#: What an SCM can do beyond answering the protocol. An adapter declares the subset it really
#: implements (same discipline as `Executor.capabilities`): a capability announced and absent is
#: worse than absent, the caller relies on it.
#:
#: - `merge_at_commit`: `enqueue_merge` names the commit the pull request's head must be at, and
#:   the forge refuses the merge when the head is elsewhere (ADR 0171). The orchestrator never asks
#:   an adapter without it to merge: it refuses, rather than merge a head no gate judged.
#: - `read_code`: `read_code` and `list_code` read the repository's default branch (ADR 0300);
#: - `search_code`: `search_code` finds a text in it. Azure Repos has none: its code search is an
#:   extension an organisation may not have installed, on another host.
#: - `merge_sign_off`: `enqueue_merge(..., message=)` merges with the commit message it is given, so that the
#:   merge commit can carry the approvers' `Signed-off-by` lines (ADR TRANIBOR-3). An adapter without it is
#:   refused the option when it is saved, and raises `MergeMessageRefusedError` for a message.
#: - `revoke_run_token`: `mint_token(..., run_id=)` names the token after the run, and
#:   `revoke_run_token(repo, run_id)` deletes it when the run ends (#1289). GitHub needs none: its
#:   installation token dies within the hour.
SCM_CAPABILITIES: frozenset[str] = frozenset(
    {"merge_at_commit", "merge_sign_off", "read_code", "search_code", "revoke_run_token"}
)


#: Whether a repository may be read by anyone (TRANIBOR-1). `unknown` is what a forge that fails, stalls or
#: refuses answers, and what an adapter without the call is taken for: it is never assumed private.
RepoVisibility = Literal["public", "private", "unknown"]


def visibility_of(raw: Any) -> RepoVisibility:
    """A forge's own word for a repository's visibility as ours: `public` is public, `private` and
    `internal` (readable only by the forge's members) are private, anything else is `unknown`."""
    word = str(raw or "").lower()
    if word == "public":
        return "public"
    if word in {"private", "internal"}:
        return "private"
    return "unknown"


class MergeMessageRefusedError(Exception):
    """A merge that carries a commit message (ADR TRANIBOR-3) the connector will not make: it declares no
    `merge_sign_off`, the merge method has no message of its own (a rebase), a merge queue may not honour
    it, or the option is on and no message was given. Nothing is merged and a retry changes nothing: the
    caller turns it into a non-retryable error."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def readable(raw: bytes | None) -> str | None:
    """The text of a file of a repository, `None` when it holds none (a binary file, or no content)."""
    if raw is None or b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def merge_at_commit_refusal(scm: Any) -> str | None:
    """Why `scm` cannot merge the commit the gates judged (ADR 0171), or None when it can.

    The gates rule on one commit; a merge that names none merges whatever the branch holds by then.
    An adapter that cannot name it is refused, never called (ADR 0101).
    """
    if "merge_at_commit" in getattr(scm, "capabilities", frozenset()):
        return None
    return (
        f"the `{type(scm).__name__}` SCM declares no `merge_at_commit`: it cannot hold a merge to the "
        "commit the gates judged, so the platform does not merge through it"
    )


@runtime_checkable
class ScmAdapter(Protocol):
    """The SCM: branches, PRs, checks, merge queue. The tokens are minted per run."""

    #: What THIS adapter can do, taken from `SCM_CAPABILITIES`.
    capabilities: frozenset[str]

    async def mint_token(self, repo: str, ttl_s: int, scopes: list[str]) -> str: ...
    async def ensure_branch(self, repo: str, name: str, base: str) -> None: ...
    #: Whether the branch exists on the repository (S22-46): no pull request is asked for without one.
    async def branch_exists(self, repo: str, name: str) -> bool: ...
    #: The commit the branch points at now, `None` when the branch does not exist (ADR 0171): the
    #: gates judge that commit, not whatever the name designates a moment later.
    async def head_of(self, repo: str, branch: str) -> str | None: ...
    async def commit_files(self, repo: str, branch: str, files: dict[str, str], message: str) -> str: ...
    async def open_pr(self, repo: str, head: str, base: str, title: str, body: str, draft: bool) -> PrRef: ...
    async def update_pr(self, ref: PrRef, body: str | None, draft: bool | None) -> None: ...
    async def comment_pr(self, ref: PrRef, body: str) -> str: ...
    async def get_pr(self, ref: PrRef) -> PrState: ...
    async def request_review(self, ref: PrRef, reviewers: list[str]) -> None: ...
    #: Merge the pull request at `sha`, the commit the gates judged (ADR 0171). Its head elsewhere is a
    #: `HeadMovedError` and nothing is merged; already merged at `sha`, it is left as it is.
    #: With `message` (a connector with `merge_sign_off`), the merge commit's whole message: its headline, a
    #: blank line, its body. A connector without the capability raises `MergeMessageRefusedError` for one.
    async def enqueue_merge(self, ref: PrRef, sha: str, *, message: str | None = None) -> None: ...
    async def compare(self, repo: str, base: str, head: str) -> DiffSummary: ...
    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> list[InboundEvent]: ...


@runtime_checkable
class CiAdapter(Protocol):
    async def status_for(self, repo: str, sha: str) -> CiStatus: ...
    async def logs(self, run_ref: str, tail: int = 500) -> str: ...
    #: `repo`: its name on the adapter's own forge; its clone URL for a CI that serves none (Tekton).
    async def trigger(self, repo: str, ref: str, pipeline: str) -> str: ...
    def parse_event(self, headers: Mapping[str, str], body: bytes) -> list[InboundEvent]: ...


@runtime_checkable
class CdAdapter(Protocol):
    async def current_revision(self, app: str) -> str: ...
    async def promote(self, env: str, changes: list[Change], release: str) -> PromotionRef: ...
    async def health(self, app: str) -> Health: ...
    async def rollout_status(self, app: str) -> RolloutState: ...
    async def abort_rollout(self, app: str) -> None: ...
    async def set_sync_window(self, app: str, windows: list[Window]) -> None: ...

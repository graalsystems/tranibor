# SPDX-License-Identifier: Apache-2.0
"""`tranibor ask`: one turn of a durable conversation with an assistant, streamed, scriptable (ADR 0154 §3).

The terminal is a surface of the platform, not an agent: the turn runs on the platform, under the assistant's
installation, its caps and its audit; nothing runs here. The conversation is the durable one of ADR 0134, so a
conversation opened here is resumed in the console, through the MCP door or here again (`--conversation`,
`--continue`).

Standard output carries the answer and nothing else, so `tranibor ask "…" > answer.md` keeps only it. What a
person reads beside it goes to standard error: the conversation's id, the tokens and the money, and every
write the assistant proposed during this turn with where to confirm it. A write is never confirmed from here:
the confirmation is the console's until a developer-surface session exists (ADR 0154 §6-7).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Annotated, Any

import typer

from . import money, theme
from .client import ApiError, Client, NoOrganisationError

#: The answer's statuses a turn ends with (`AgentResponse.status`).
COMPLETED = "completed"
#: The conversation statuses a new message continues (`ConversationSummary.status`): `idle` is reopened.
RESUMABLE = frozenset({"open", "idle"})


class AskError(RuntimeError):
    """A readable reason the turn was not sent."""


def ask(
    message: Annotated[
        str | None,
        typer.Argument(help="what to say; `-` or nothing reads it from standard input"),
    ] = None,
    assistant: Annotated[
        str | None,
        typer.Option("--assistant", "-a", help="the assistant's slug; the only one ready for you otherwise"),
    ] = None,
    conversation: Annotated[
        str | None, typer.Option("--conversation", "-c", help="continue this conversation (its id)")
    ] = None,
    resume: Annotated[
        bool, typer.Option("--continue", help="continue the assistant's most recent conversation")
    ] = False,
    about: Annotated[
        str | None,
        typer.Option(
            "--about",
            help="what the discussion is about: a work item's key (REC-12 or `org:REC-12`) "
            "or a project (`org:project`); reuses the most recent open discussion about it, or opens one",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help="the discussion's model from this turn on, one the organisation allows "
            "(`default` goes back to the assistant's); kept for the turns after",
        ),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="print one JSON object once the turn ended, nothing while it runs")
    ] = False,
    org: Annotated[
        str | None, typer.Option("--org", help="the organisation; the profile's otherwise")
    ] = None,
) -> None:
    """Ask an assistant, as one turn of a conversation the platform keeps.

    The answer streams to standard output; the conversation's id, its cost and the writes the assistant
    proposed (with where to confirm them) go to standard error. Exit code 0 when the turn completed, 1
    otherwise.
    """
    from . import main

    err = theme.console(stderr=True)
    text = _message(message)
    if conversation and resume:
        main.fail("`--conversation` and `--continue` are two ways to choose one conversation: give one")
    if conversation and about:
        main.fail("`--conversation` already has its subject: give `--about` only to open or reuse one")
    if resume and about:
        main.fail("`--continue` and `--about` are two ways to choose one conversation: give one")
    api = main.client()
    try:
        cid, reused = (
            (conversation, True) if conversation else _conversation(api, org, assistant, resume, about)
        )
        before = set() if not (reused or resume) else {a["id"] for a in _actions(api, cid)}
    except (AskError, NoOrganisationError, ApiError) as exc:
        main.fail(str(exc))
        return
    streamed, final = _turn(api, cid, text, echo=not as_json, model=model)
    # The turn's answer is its last text: what streamed before a tool call is the model's working.
    answer = str((final or {}).get("output_text") or "") or streamed
    if not as_json and answer and not streamed:
        sys.stdout.write(answer)
    if not as_json and answer and not answer.endswith("\n"):
        sys.stdout.write("\n")
    sys.stdout.flush()
    proposed = [a for a in _actions(api, cid) if a["id"] not in before and a.get("status") == "proposed"]
    pending = [
        {"id": a["id"], "summary": a.get("summary") or "", "confirm_url": confirm_url(api, cid, a["id"])}
        for a in proposed
    ]
    status = str((final or {}).get("status") or "failed")
    if as_json:
        document = {
            "conversation_id": cid,
            "status": status,
            "text": answer,
            "pending_actions": pending,
            "usage": (final or {}).get("usage") or {},
            "error": (final or {}).get("error"),
        }
        sys.stdout.write(json.dumps(document, ensure_ascii=False) + "\n")
    else:
        _footer(err, api, cid, final or {}, pending)
    if status != COMPLETED:
        raise typer.Exit(1)


def _message(message: str | None) -> str:
    """The argument, or standard input for `-` or nothing; an empty message is refused before any call."""
    from . import main

    text = sys.stdin.read() if message in (None, "-") else str(message)
    if not text.strip():
        main.fail("nothing to ask: give a message, or pipe one into `tranibor ask -`")
    return text


#: A work item's tracker key (`REC-12`); a project's slug is lower case, so the two never collide (the same
#: rule as the API's `scope_from_about`).
_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")


def about_scope(about: str) -> tuple[dict[str, str], str | None]:
    """`(scope, organisation)` of `--about`: `org:project` (or `org/project`) names a project and its
    organisation, `org:KEY` (`northwind:REC-12`, an upper-case tracker key) a work item of that organisation;
    anything else is a work item's key (or id), in the organisation the profile gives."""
    text = about.strip()
    if not text:
        raise AskError("`--about` is empty: give a work item's key (REC-12) or `org:project`")
    org, sep, project = text.replace("/", ":", 1).partition(":")
    if sep:
        if not org or not project:
            raise AskError(f"`--about {text}`: a project is `org:project`")
        if _KEY.fullmatch(project):
            return {"kind": "work_item", "ref": f"{org}:{project}"}, org
        return {"kind": "project", "ref": f"{org}:{project}"}, org
    return {"kind": "work_item", "ref": text}, None


def _conversation(
    api: Client, org: str | None, assistant: str | None, resume: bool, about: str | None = None
) -> tuple[str, bool]:
    """`(conversation, existing)`: the assistant's most recent one with `--continue`, the most recent open
    one about `--about`'s subject (else a new one opened with that scope), a new one otherwise."""
    scope, scope_org = about_scope(about) if about else (None, None)
    if org and scope_org and org != scope_org:
        raise AskError(f"`--org {org}` and `--about {about}` name two organisations: give one")
    organisation = api.profile.organisation(org or scope_org)
    slug = _assistant(api, organisation, assistant)
    if resume or scope:
        params: dict[str, Any] = {"limit": 50}
        if scope:
            params |= {"scope_kind": scope["kind"], "scope_ref": scope["ref"]}
        page = api.get("/me/conversations", params=params)
        for summary in page.get("items") or []:
            if (
                summary.get("org") == organisation
                and summary.get("assistant") == slug
                and summary.get("status") in RESUMABLE
            ):
                return str(summary["id"]), True
    opened = api.post(
        f"/me/assistants/{organisation}/{slug}/conversations", json={"scope": scope} if scope else {}
    )
    return str(opened["id"]), False


def _assistant(api: Client, organisation: str, chosen: str | None) -> str:
    """The assistant asked for, if the person's audience holds it and it is ready; else the only ready one."""
    mine = [a for a in api.get("/me/assistants").get("items") or [] if a.get("org") == organisation]
    if chosen:
        found = next((a for a in mine if a.get("slug") == chosen), None)
        if found is None:
            raise AskError(f"no assistant `{chosen}` for you in {organisation} (`tranibor ask --help`)")
        if found.get("status") != "ready":
            raise AskError(f"the assistant `{chosen}` is {found.get('status')}: its owners must complete it")
        return chosen
    ready = sorted(str(a["slug"]) for a in mine if a.get("status") == "ready")
    if len(ready) == 1:
        return ready[0]
    if not ready:
        raise AskError(f"no assistant is ready for you in {organisation}")
    names = ", ".join(ready)
    raise AskError(
        f"several assistants are ready for you in {organisation}: choose one with --assistant ({names})"
    )


def _actions(api: Client, cid: str) -> list[dict[str, Any]]:
    return list(api.get(f"/me/conversations/{cid}/actions").get("items") or [])


#: What `--model` says to go back to the assistant version's model.
DEFAULT_MODEL = "default"


def chosen_model(model: str) -> str | None:
    """What `--model` sends as `model` (S63-92, ADR 0327): the name, or `null` for `--model default`. Shared
    by `tranibor ask` and `tranibor chat`."""
    return None if model.strip().lower() == DEFAULT_MODEL else model.strip()


def message_body(text: str, model: str | None) -> dict[str, Any]:
    """The turn's request: with `--model`, the discussion's model from this turn on (S63-92, ADR 0327), `null`
    for `--model default`; a model the organisation does not allow is refused before the turn starts."""
    body: dict[str, Any] = {"input": text, "stream": True}
    if model is not None:
        body["model"] = chosen_model(model)
    return body


def _turn(
    api: Client, cid: str, text: str, *, echo: bool, model: str | None = None
) -> tuple[str, dict[str, Any] | None]:
    """Send the message and follow the turn: each delta written as it comes. Leaving the stream (Ctrl-C)
    cancels the turn on the platform, which books what it spent (S63-04b)."""
    from . import main

    chunks: list[str] = []
    final: dict[str, Any] | None = None
    body = message_body(text, model)
    try:
        for event, data in api.stream_events("POST", f"/me/conversations/{cid}/messages", json=body):
            if event == "response.output_text.delta":
                chunk = str(data.get("delta") or "")
                chunks.append(chunk)
                if echo:
                    sys.stdout.write(chunk)
                    sys.stdout.flush()
            elif event in ("response.completed", "response.failed"):
                final = data
            elif event == "error":
                detail = data.get("detail") or data.get("text") or "the turn was refused"
                final = {
                    "status": "failed",
                    "error": {"code": str(data.get("status") or "error"), "message": str(detail)},
                }
    except ApiError as exc:
        main.fail(str(exc))
    except KeyboardInterrupt:
        theme.console(stderr=True).print(
            "\ninterrupted: the platform cancels the turn and books what it spent"
        )
        raise typer.Exit(130) from None
    return "".join(chunks), final


def confirm_url(api: Client, cid: str, action_id: str) -> str:
    """Where the person confirms a proposed write: the console's conversation page, as the MCP door's
    `confirm_url` (`services/conversation_actions.confirm_url`). The CLI knows the instance's address, which
    is the console's when the CLI was installed from it (S62-08); the REST answer does not carry the link yet
    (ADR 0154 G1)."""
    return confirm_link(api.profile.api_url, cid, action_id)


def confirm_link(api_url: str, cid: str, action_id: str) -> str:
    return f"{api_url.rstrip('/')}/ask/{cid}?action={action_id}"  # the canonical page (S63-94)


def _footer(err: Any, api: Client, cid: str, final: dict[str, Any], pending: list[dict[str, str]]) -> None:
    """What a person reads beside the answer, on standard error."""
    usage = final.get("usage") or {}
    error = final.get("error") or {}
    if final.get("status") != COMPLETED:
        reason = error.get("message") or "the turn did not complete"
        err.print(theme.badge(theme.status_of("failed"), err), f"{reason} ({error.get('code') or 'failed'})")
    summary = api.get(f"/me/conversations/{cid}")
    cost = money.Pricing(api, summary.get("org") or api.profile.org or None).text(
        money.amount(summary), places=4
    )
    err.print(
        f"conversation {cid} · {int(usage.get('input_tokens') or 0)} in / "
        f"{int(usage.get('output_tokens') or 0)} out tokens · "
        f"{cost} spent in this conversation",
        markup=False,
    )
    for action in pending:
        err.print(theme.badge(theme.WAITING, err), action["summary"], markup=False)
        err.print(f"  confirm or refuse: {action['confirm_url']}", markup=False, soft_wrap=True)

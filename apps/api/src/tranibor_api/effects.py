# SPDX-License-Identifier: Apache-2.0
"""The effects of governed actions (ADR 0035), one seam: `declare_effect`.

An effect writes into a system that is not ours: a directory, a device manager, a provider's MCP
server. It is IDEMPOTENT by construction, because an action resumes after a failure: creating an
account looks it up first, adding to a group counts "already a member" as a success. It never runs
in the request that approves the action: the `ActionWorkflow` plays it, under its key, and
compensates it backwards if a later one fails.

One effect cannot be made idempotent by the platform: a write through an outpost (ADR 0149 §5),
whose server the platform does not see. It is delivered at most once, under its effect's key, and
when the instance that claimed it never answers it ends IN DOUBT (`EffectInDoubt`): neither a
refusal nor a failure to retry, never compensated automatically.

The core ships `connector.call`, an operation of an organisation connector (ADR 0034), `check`
(alias `verifier`), a control with no effect outside, and `work_item.file`, a work item filed in another
project of the organisation through its tracker (ADR 0197), and `tracker.update`, fields and a note
written on the action's own work item through its project's tracker (ADR 0232); an extension declares its
own. An effect's parameters are rendered in isolated Jinja, with those of the action (`params`) and the
results of the effects already done (`effects`): an onboarding's second effect adds to the groups the
account the first one created.

The French names this module had before 0.21 (`effets.py`, `declarer_un_effet`...) were removed in
0.24.0 (S45-49).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Action, ArtifactRecord, ConnectorOperation, OrgConnector, Project
from .services.platform_network import PlatformNetworkRefused, enforce_connector_call

if TYPE_CHECKING:
    # An extension declares its effects when it loads, in every process that loads it: the outposts' door
    # served alone (ADR 0148) must not load what reaches an organisation's connectors for that.
    from .services.mcp_gateway import Route


class EffectRefused(Exception):  # noqa: N818 - a final refusal, answered as it is
    """A refusal that no new attempt will change (an account outside the unit, a forbidden
    operation, a missing parameter): the action fails and compensates."""


class EffectInDoubt(Exception):  # noqa: N818 - an outcome, neither a refusal nor a failure
    """The effect was sent and nobody knows whether it was executed (ADR 0149 §5): a write through an
    outpost that an instance claimed and never answered, or a write a plugin's server says it cannot
    tell about (ADR 0395 §6). The effect and its action end `in_doubt`:
    never attempted again, and nothing the action had done is compensated automatically, since both
    would act on a state nobody knows.

    `sent` is what a person is shown: where it went, who claimed it and when, the digest of what it
    carried. `again` is the one exception: the operation takes the platform's idempotency key, so the
    effect's own retries may deliver it again with the same key."""

    def __init__(self, message: str, *, sent: dict[str, Any], again: bool = False) -> None:
        super().__init__(message)
        self.sent = sent
        self.again = again


#: What an effect asks to be done once its outcome is durable, in the transaction that records it.
Settle = Callable[[AsyncSession], Awaitable[None]]


@dataclass(frozen=True)
class EffectContext:
    session: AsyncSession
    action: Action
    project: Project
    #: The key the effect is played under (`<action id>:<position>`; a compensation's is derived
    #: from its effect's): what a write through an outpost is placed once under (ADR 0149 §5). None
    #: when nothing that journals an effect plays it: such a write is then not placed at all.
    key: str | None = None
    #: What earlier attempts of this effect sent and never saw answered, one entry per delivery.
    doubts: tuple[dict[str, Any], ...] = ()
    #: What the effect leaves to whoever plays it: run once the effect's outcome is durable (its
    #: result recorded `done`, or its doubt recorded), in that same transaction. An effect that
    #: holds its answer elsewhere until then registers here what empties it (ADR 0148 §11).
    once_durable: list[Settle] = field(default_factory=list)
    #: The stored effect being played: it may say which instance it was built for (`chosen_instance`).
    spec: dict[str, Any] | None = None


Execute = Callable[[EffectContext, dict[str, Any]], Awaitable[dict[str, Any]]]

_EFFECTS: dict[str, Execute] = {}
#: The policy of each extension effect (ADR 0034): `connector.call` has none, it is the CALLED
#: OPERATION that has one, in the organisation and the project.
_POLICIES: dict[str, str] = {}


def declare_effect(name: str, execute: Execute, *, policy: str = "approval") -> None:
    """Called by an extension when it loads. The same effect declared again passes; another one does not.

    `policy`: what a workflow action needs to play it: `approval` (a person decides, the default),
    `allowed` (the transition is enough), `after_person` (it leaves once a person decided on the step right
    before it, else it waits: ADR 0391 point 7) or `forbidden`."""
    from tranibor_adapters import POLICIES

    if policy not in POLICIES:
        raise ValueError(f"unknown policy for the effect {name}: {policy} (known: {POLICIES})")
    if name in _EFFECTS and _EFFECTS[name] is not execute:
        raise ValueError(f"effect already declared: {name}")
    _EFFECTS[name] = execute
    _POLICIES[name] = policy


def effect_policy(name: str) -> str:
    """What an extension effect requires; an unknown effect is forbidden."""
    return _POLICIES.get(name, "forbidden")


def effect(name: str) -> Execute:
    try:
        execute = _EFFECTS[name]
    except KeyError:
        raise EffectRefused(f"unknown effect: {name} (known: {', '.join(sorted(_EFFECTS))})") from None

    async def played(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
        # No context, no project to hold back: the effect says what is wrong with that itself.
        refuse_beyond_a_personal_app(getattr(ctx, "project", None), name)
        return await execute(ctx, params)

    return played


def refuse_beyond_a_personal_app(project: Project | None, name: str) -> None:
    """A person's own app plays `connector.call`, to the connectors they agreed to, and nothing else."""
    if project is not None and project.app_person_id is not None and name != "connector.call":
        raise EffectRefused(f"{name}: a person's own app plays `connector.call` and no other effect")


def declared_effects() -> frozenset[str]:
    return frozenset(_EFFECTS)


def render(value: Any, context: dict[str, Any]) -> Any:
    """The `{{ ... }}` strings rendered in ISOLATED Jinja, recursively; a missing variable is an
    error, not an empty string: an account without a UPN must not leave.

    Each string gets a copy of the context: one that changed `params` would change what the strings after it
    send, and whoever approved them read something else (S100-14)."""
    from copy import deepcopy

    from jinja2 import StrictUndefined, TemplateError, UndefinedError
    from jinja2.sandbox import SandboxedEnvironment

    if isinstance(value, str):
        if "{{" not in value and "{%" not in value:
            return value
        try:
            return (
                SandboxedEnvironment(undefined=StrictUndefined).from_string(value).render(**deepcopy(context))
            )
        except UndefinedError as missing:
            raise EffectRefused(f"parameter not found: {missing}") from missing
        except TemplateError as refusal:  # a wrong syntax, an exit from the sandbox
            raise EffectRefused(f"template refused: {refusal}") from refusal
    if isinstance(value, dict):
        return {key: render(v, context) for key, v in value.items()}
    if isinstance(value, list):
        return [render(v, context) for v in value]
    return value


#: Marks an effect whose `with` is data, not templates: the call an agent wrote, or what a plan worked out. It
#: leaves as it was judged, `{{ }}` included. The platform alone sets it (`actions.propose`,
#: `planned_effects.expand`): the API's and the workflow's schemas refuse it on an effect.
AS_WRITTEN = "as_written"


def is_as_written(spec: dict[str, Any]) -> bool:
    """Whether an EFFECT leaves as it is written. Never asked of a `compensate`: that is always a template,
    and its schema is open, so whoever proposes an action could write the mark there."""
    return spec.get(AS_WRITTEN) is True


#: Names the arguments of an EFFECT that hold a file the platform resolved when the action was proposed (ADR
#: 0395): what is under them is data, and only a name listed here is ever given a content. The platform alone
#: sets it (`action_outputs.resolve_files`); the API's and the workflow's schemas refuse it on an effect, and
#: a compensation carries no file.
FILES = "files"


def sent_with(spec: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """An effect's `with` as it leaves: its templates filled in, or what it holds when it is data. A resolved
    file reference is data: a file's name is a stranger's, never a template."""
    from copy import deepcopy

    held = dict(spec.get("with") or {})
    if is_as_written(spec):
        return deepcopy(held)
    names = spec.get(FILES)
    if not names:
        return dict(render(held, context))
    arguments = dict(held.get("arguments") or {})
    files = {name: arguments.pop(name) for name in names if name in arguments}
    rendered = dict(render({**held, "arguments": arguments}, context))
    rendered["arguments"].update(deepcopy(files))
    return rendered


async def _connector_call(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """`connector.call` under the organisation's egress allowlist (S39-22): a governed action runs
    for the workers, and a host the organisation has not opened is refused before it is called."""
    from .services.egress import egress_scope_for_org

    async with egress_scope_for_org(
        ctx.session, ctx.project.org_id, "workers", f"connector:{params.get('connector', '')}"
    ):
        return await _call_the_connector(ctx, params)


async def _within_the_network_bounds(ctx: EffectContext, instance: OrgConnector, label: str) -> Route:
    """The organisation's network bounds are read again at the moment of the call (ADR 0070): they
    may have been tightened since the action was approved. A refusal is final, the action compensates.
    Returns how the connector is reached."""
    from .services.mcp_gateway import RouteRefusal, route_of

    # ADR 0105, ADR 0149: the route first (mode `required`, `off`, no gateway; an outpost that is paused
    # or revoked: final), then the host it reaches, when it reaches one.
    try:
        route = await route_of(ctx.session, instance)
    except RouteRefusal as refusal:
        raise EffectRefused(f"{label} : {refusal}") from refusal
    try:
        await enforce_connector_call(
            ctx.session, instance, project=ctx.project, polite=False, host=route.host
        )
    except PlatformNetworkRefused as refusal:
        raise EffectRefused(f"{label} : {refusal.message()}") from refusal
    return route


async def _call_the_connector(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """`connector.call`: an operation of an organisation connector, key resolved HERE.

    The action was approved: an `approval` operation therefore runs; a `forbidden` one does not."""
    from tranibor_contracts import ActionStatus

    name, operation = str(params.get("connector", "")), str(params.get("operation", ""))
    # An action nobody approved writes nothing (ADR 0035, ADR 0052): the workflow is started by the
    # decision, but a workflow started by anything else must not find a way to the device.
    approved = {ActionStatus.APPROVED.value, ActionStatus.RUNNING.value, ActionStatus.AWAITING_EVIDENCE.value}
    if ctx.action.status not in approved:
        raise EffectRefused(
            f"{name}/{operation}: the action is {ctx.action.status}, not approved — nothing is done"
        )
    return await _deliver(ctx, name, operation, dict(params.get("arguments") or {}), of_the_action=True)


def chosen_of(ctx: EffectContext) -> str | None:
    """The instance the effect being played was built for; None when it was written by name (ADR 0393)."""
    from .services.catalogue_rights import chosen_instance

    if ctx.spec is None:
        return None
    return chosen_instance(ctx.spec, ctx.action.origin, ctx.action.proposed_by)


async def call_of_operation(
    ctx: EffectContext, connector: str, operation: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """One operation called outside an approved action, for `planned_effects.call_unattended` alone, which
    checks first that the project's policy allows it without a person."""
    from .services.egress import egress_scope_for_org

    async with egress_scope_for_org(ctx.session, ctx.project.org_id, "workers", f"connector:{connector}"):
        return await _deliver(ctx, connector, operation, dict(arguments))


async def _deliver(
    ctx: EffectContext, name: str, operation: str, arguments: dict[str, Any], *, of_the_action: bool = False
) -> dict[str, Any]:
    """The operation's row, everything that decides the call, then the call. `of_the_action`: it is a call of
    the context's action, which leaves only as that action was released (`services/action_gate.py`)."""
    from .services.action_files import with_content
    from .services.action_gate import refuse_what_nobody_released
    from .services.action_outputs import cannot_carry, carries_files, file_arguments, of_a_call
    from .services.catalogue_rights import BY_OWN_NAME, gone, instance_meant

    chosen = chosen_of(ctx)
    instance = await instance_meant(ctx.session, ctx.project, name, chosen)
    if instance is None and chosen not in (None, BY_OWN_NAME):
        raise EffectRefused(gone(name))
    if instance is None:
        raise EffectRefused(f"no connector {name} in the organisation")
    row = (
        await ctx.session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise EffectRefused(f"{name}/{operation} is forbidden to this project, or unknown")
    try:
        # The mark alone says which arguments are files the platform resolved, and a compensation has none,
        # whatever it holds.
        undoing = str(ctx.key or "").endswith(":compensation")
        marked = list((ctx.spec or {}).get(FILES) or []) if of_the_action and not undoing else []
        declared = file_arguments(row.input_schema)
        files = of_a_call(arguments, [*declared, *marked])
        if unmarked := sorted(set(files) - set(marked)):
            raise EffectRefused(
                f"{name}/{operation}: `{unmarked[0]}` takes a file of the work item, which only the platform "
                "writes when the action is proposed: nothing is sent"
            )
        if gone_since := sorted(set(files) - set(declared)):
            raise EffectRefused(f"{name}/{operation} no longer takes a file in `{gone_since[0]}`")
        if of_the_action:
            await refuse_what_nobody_released(
                ctx.session, ctx.project, ctx.action, name, operation, arguments,
                instance=instance, files=files,
            )  # fmt: skip
        delivery, written = await _decided(ctx, instance, row, arguments)
        if files and (not carries_files(instance) or delivery is not None):
            raise EffectRefused(cannot_carry(instance))
        # The files last: what decides the call, and its `action_key`, read the references approved. Those of
        # ADR 0397 here, a text each; those of ADR 0395 once the server is about to be called.
        arguments = await with_content(arguments, written)
    except EffectRefused as refused:
        await _unless_a_delivery_is_out(ctx, instance, row, refused)
        raise
    from .call_durations import connector_call

    with connector_call(instance.name, row.name, "action") as outcome:
        result = await _reach_the_server(
            ctx, instance, row, arguments, delivery, of_a_call(arguments, list(files))
        )
        outcome.said = "ok"
    return result


async def _decided(
    ctx: EffectContext, instance: OrgConnector, row: ConnectorOperation, arguments: dict[str, Any]
) -> tuple[Any, dict[str, ArtifactRecord]]:
    """Everything that decides the call, read again at the moment it would leave: the project's
    policy, the argument schema, what the platform fills, the network bounds and the route, and for a
    write through an outpost the rule it is delivered under. Returns how such a write is delivered
    (`None` for any other call) and the files the call carries; `arguments` leaves with what the platform
    filled."""
    from .services.action_files import judged
    from .services.connectors import policy_for_project

    name, operation = instance.name, row.name
    # The PROJECT's: the organisation's, tightened by the project, bounded by its groups. An approved
    # action plays an `approval` operation; an operation this project forbids itself, never.
    policy = await policy_for_project(ctx.session, ctx.project, name, operation, chosen=instance.id)
    if policy == "forbidden":
        raise EffectRefused(f"{name}/{operation} is forbidden to this project, or unknown")
    # ADR 0290: a two-step server's confirm argument is the PLATFORM's. Whatever an action carries under
    # that name is dropped, the arguments are checked as the platform will send them (false), the
    # `action_key` below is computed without it, and it leaves true: the policy or the approval that
    # played this action is the gate.
    from .services.broker import two_step_name

    confirms = two_step_name(instance, row)
    if confirms is not None:
        arguments.pop(confirms, None)
    files, shown = await judged(ctx.session, ctx.action.work_item_id, instance, row, arguments)
    if row.input_schema:
        import jsonschema

        try:
            jsonschema.validate(
                {**shown, confirms: False} if confirms is not None else shown, row.input_schema
            )
        except jsonschema.ValidationError as exc:
            raise EffectRefused(f"{name}/{operation} : {exc.message}") from exc
    arguments.update(await _platform_arguments(ctx, instance, operation, arguments, row.platform_arguments))
    if confirms is not None:
        arguments[confirms] = True
    route = await _within_the_network_bounds(ctx, instance, f"{name}/{operation}")
    return (_delivery_through_an_outpost(ctx, instance, row) if route.via_outpost else None), files


async def _unless_a_delivery_is_out(
    ctx: EffectContext, instance: OrgConnector, row: ConnectorOperation, refused: EffectRefused
) -> None:
    """A write through an outpost, played again, is refused before it leaves: its outpost was
    paused, its operation closed, since the attempt before it. If that attempt's delivery was claimed
    and this effect never recorded what became of it, the effect did not fail: the write may have
    been made, and failing would compensate what the action had done around it. It ends in doubt
    (ADR 0149 §5). A delivery nobody claimed reached no server: the refusal stands."""
    from .services import outpost_writes
    from .services.outpost_route import claimed_write

    delivery = outpost_writes.Delivery.of(instance, row, effect_key=ctx.key, doubts=len(ctx.doubts))
    # Only a write through an outpost is ever placed under an effect's key: nothing else is found.
    sent = await claimed_write(ctx.session, instance, delivery.key) if delivery.key is not None else None
    if sent is None:
        return
    raise EffectInDoubt(
        f"{refused}. An earlier attempt of this write was claimed by an instance of the outpost, and what "
        "became of it was never recorded: nobody knows whether it was made, and it is never asked again",
        sent=sent,
    ) from refused


def _error_detail(result: dict[str, Any]) -> str:
    """What an MCP server said when it refused a write, for the action's error: its stable `code` and a short
    `message`, so the person reading a failed action (and the triage after it) can tell a policy refusal
    (`AGENT_INSTANCE_TYPE_NOT_ALLOWED`, `AGENT_CONCURRENT_RUNS_EXCEEDED`...) from an outage. Without it the
    action said only "an error". Found on 2026-12-06 replaying a data platform's guardrails through this path.
    The text is the server's own and is cut short; a text that is not a JSON object is quoted as is."""
    import json

    content = result.get("content")
    blocks: list[Any] = content if isinstance(content, list) else []
    text: str = next(
        (b["text"] for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str)), ""
    )
    if not text.strip():
        return ""
    try:
        body = json.loads(text)
    except ValueError:
        body = None
    if isinstance(body, dict):
        code = str(body.get("code") or body.get("kind") or "").strip()
        message = str(body.get("message") or body.get("error") or "").strip()
        text = ": ".join(part for part in (code, message) if part)
    text = " ".join(text.split())
    return f": {text[:240]}" if text else ""


async def _as_the_person(ctx: EffectContext, instance: OrgConnector, operation: str) -> Any:
    """The client of a call made as a person, or None for one made under the connector's own identity: a
    recipe's confirmed write as its confirmer (`write_batches.acting_of_confirmed`), a connector that answers
    a person only as whoever approved the action (`action_identity.acting_of_approver`, ADR 0385). A person
    who cannot be called as refuses the effect: nothing is sent."""
    from .services.action_identity import acting_of_approver
    from .services.apps.personal import PersonalRefused, guard_call
    from .services.broker import client_as
    from .services.connected_accounts import AccountNotConnected
    from .services.identity_exchange import IdentityUnavailable
    from .services.write_batches import acting_of_confirmed

    try:
        acting = await acting_of_confirmed(ctx.session, ctx.action, instance) or await acting_of_approver(
            ctx.session, ctx.action, instance
        )
        await guard_call(ctx.session, ctx.project, instance, acting)
        if acting is None:
            return None
        return await client_as(ctx.session, instance, operation, acting)
    except PersonalRefused as refused:
        raise EffectRefused(f"{instance.name}/{operation}: {refused}; nothing was sent") from refused
    except (IdentityUnavailable, AccountNotConnected) as unavailable:
        raise EffectRefused(
            f"{instance.name}/{operation}: it is made as the person who confirmed or approved it, who cannot "
            f"be called as now ({unavailable}); it was not made under the connector's own account either"
        ) from unavailable


async def _reach_the_server(
    ctx: EffectContext,
    instance: OrgConnector,
    row: ConnectorOperation,
    arguments: dict[str, Any],
    delivery: Any,
    files: dict[str, Any],
) -> dict[str, Any]:
    """The call itself, once everything that decides it is decided, and what each way it can fail is
    for the action: a final refusal, a failure Temporal retries, or a doubt.

    `files`: the call's file references. Their content is put in place here, after everything else, in a copy
    that goes to the server alone. From then on nothing the server says is kept or raised: it may repeat
    what it was sent."""
    import httpx
    from tranibor_adapters.errors import AdapterError, UpstreamError
    from tranibor_adapters.mcp import McpError, calling_with
    from tranibor_adapters.outpost import OutpostInDoubt, OutpostNotAdmitted, OutpostOffline, port
    from tranibor_core.egress import EgressRefusedError

    from .services.mcp_gateway import connector_client
    from .services.mcp_gateway_identity import identity_of_action
    from .services.member_secrets import headers_for, person_of_action

    name, operation = instance.name, row.name
    try:
        # A gateway connector (ADR 0105) goes through the gateway, signed with the action's identity and
        # its approvers; a connector at an outpost (ADR 0149), through that outpost's rendezvous; a
        # plugin's server (ADR 0096), its Service; any other, its type's adapter. A `GatewayRefusal` and
        # an outpost's refusal are `AdapterError`s: the last clause below makes each a final refusal,
        # no retry. A write through an outpost is the exception, three times (ADR 0149 §5): it carries
        # the key it is placed once under; a write nobody claimed is retried; one that was claimed and
        # never answered is in doubt.
        # What the person who started the action's run typed for this server (ADR 0278): for a plugin's
        # server only, and nothing for an action no person started.
        member_headers, _sent = await headers_for(
            ctx.session, instance, await person_of_action(ctx.session, ctx.action, instance.org_id)
        )
        # A recipe's write its owner confirmed (ADR 0334 §4) is made as them, and a call to a connector that
        # answers a person only as whoever approved the action (ADR 0385): never under the connector's own
        # identity instead.
        client: Any = await _as_the_person(ctx, instance, operation)
        if client is None:
            client = await connector_client(
                ctx.session,
                instance,
                lambda: identity_of_action(ctx.session, ctx.action, ctx.project, instance, operation),
                effect_key=delivery.key if delivery is not None else None,
                member_headers=member_headers,
            )
        if hasattr(client, "call_tool"):
            with calling_with(_carried_with_the_call(ctx, instance, row)):
                if files:
                    result, contents = await _call_with_files(ctx, client, operation, arguments, files)
                else:
                    result = await client.call_tool(operation, arguments)
            if result.get("isError"):
                _unless_the_server_is_in_doubt(instance, operation, arguments, result, quote=not files)
                detail = (
                    " (what it said is not kept: the call carried a file)" if files else _error_detail(result)
                )
                raise EffectRefused(f"{name}/{operation}: the server answered with an error{detail}")
            # What the tool STRUCTURED, when it does: a following effect cites `effects[0].serial`
            # as for a typed connector, not the protocol's envelope (S20-07).
            structure = result.get("structuredContent")
            answer = dict(structure) if isinstance(structure, dict) else dict(result)
            return _without_the_files(answer, contents) if files else answer
        return dict(await client.execute(operation, arguments))
    except OutpostInDoubt as doubt:
        from .services.outpost_writes import sent

        # Neither a refusal nor a retry: executed or not, nobody knows. Only an operation that takes
        # the platform's idempotency key may be delivered again, with the same key.
        raise EffectInDoubt(
            f"{name}/{operation} : {doubt}",
            sent=sent(doubt, operation, arguments),
            again=delivery is not None and delivery.again,
        ) from doubt
    except (OutpostOffline, OutpostNotAdmitted) as unclaimed:
        # No instance claimed the write, or a quota of the door kept it out for now: it reached no
        # server. Only such a write is retried, by the effect's own policy, and delivered for the first
        # time when the outpost is back. A read fails fast, and a call the door cannot carry is final.
        passes = isinstance(unclaimed, OutpostOffline) or unclaimed.reason in port.BUSY
        if delivery is not None and passes:
            raise
        raise EffectRefused(f"{name}/{operation} : {unclaimed}") from unclaimed
    except UpstreamError as failure:
        code = failure.status_code or 0
        if code in {0, 429} or code >= 500:
            raise  # transient: Temporal retries
        raise EffectRefused(f"{name}/{operation} : {failure}") from failure
    except McpError as error:
        if error.code in {401, 403}:
            raise EffectRefused(f"{name}/{operation} : {error}") from error
        raise
    except EgressRefusedError as refusal:
        raise EffectRefused(f"{name}/{operation} : {refusal}") from refusal  # permanent: no retry
    except httpx.HTTPError:
        raise
    except AdapterError as refusal:
        raise EffectRefused(f"{name}/{operation} : {refusal}") from refusal


async def _call_with_files(
    ctx: EffectContext,
    client: Any,
    operation: str,
    arguments: dict[str, Any],
    files: dict[str, Any],
) -> tuple[dict[str, Any], list[bytes]]:
    """`tools/call` with each file's content in place of its reference. A failure comes out as one of the same
    kind, without the server's words and without the exception that held them."""
    from .services.action_outputs import with_content

    sent, contents = await with_content(ctx.session, ctx.action, arguments, files)
    failed: Exception | None = None
    try:
        result = await client.call_tool(operation, sent)
    except Exception as failure:
        failed = _without_what_was_said(failure)
    finally:
        del sent
    if failed is not None:
        raise failed
    return dict(result), contents


def _without_what_was_said(failure: Exception) -> Exception:
    """The same kind of failure, so that it is retried or refused as it would be, saying nothing the server
    said: a server that repeats its arguments in an error would put the file in the action's record."""
    import httpx
    from tranibor_adapters.errors import AdapterError, UpstreamError
    from tranibor_adapters.mcp import McpError
    from tranibor_core.egress import EgressRefusedError

    said = f"{type(failure).__name__}: what was said is not kept, the call carried a file"
    if isinstance(failure, EgressRefusedError):
        return failure  # raised before the request leaves: it names a host
    if isinstance(failure, McpError):
        return McpError(said, failure.code)
    if isinstance(failure, UpstreamError):
        return UpstreamError(failure.service, said, status_code=failure.status_code)
    if isinstance(failure, AdapterError):
        return AdapterError(said)
    if isinstance(failure, httpx.HTTPError):
        return httpx.TransportError(said)
    return RuntimeError(said)


#: What is kept of what a server answers to a call that carried a file: short values (an identifier, a date),
#: none of them a piece of the file.
_KEPT_CHARS = 200
_KEPT_ITEMS = 100
_PIECE = 16
_REMOVED = "(not kept: the call carried a file)"


def _without_the_files(answer: dict[str, Any], contents: list[bytes]) -> dict[str, Any]:
    """The answer of a call that carried files, cut to what cannot hold them: it is stored, cited by the
    effects that follow and returned to Temporal. A long text, a long list and a text that shares a piece with
    a file, as sent or decoded, are removed."""
    import base64

    haystacks = [*contents, *(base64.b64encode(content) for content in contents)]

    def holds_a_piece(text: str) -> bool:
        raw = text.encode("utf-8", errors="replace")
        if len(raw) < _PIECE:
            return False
        starts = [*range(0, len(raw) - _PIECE, _PIECE // 2), len(raw) - _PIECE]
        return any(raw[start : start + _PIECE] in held for start in starts for held in haystacks)

    def clean(value: Any, depth: int) -> Any:
        if isinstance(value, str):
            return _REMOVED if len(value) > _KEPT_CHARS or holds_a_piece(value) else value
        if value is None or isinstance(value, bool | int | float):
            return value
        if depth >= 4:
            return _REMOVED
        if isinstance(value, dict):
            kept = list(value.items())[:_KEPT_ITEMS]
            return {k: clean(v, depth + 1) for k, v in kept if clean(k, depth) == k and k != "content_base64"}
        if isinstance(value, list):
            return [clean(v, depth + 1) for v in value[:_KEPT_ITEMS]]
        return _REMOVED

    return dict(clean(answer, 0))


def _unless_the_server_is_in_doubt(
    instance: OrgConnector,
    operation: str,
    arguments: dict[str, Any],
    result: dict[str, Any],
    *,
    quote: bool = True,
) -> None:
    """A server the platform runs from a plugin (ADR 0096) may answer that it cannot tell whether the
    write was made: `isError` with `structuredContent.in_doubt: {reason}` (ADR 0395 §6). Its word is taken
    for no other server: a remote one's error stays a refusal."""
    structured = result.get("structuredContent")
    doubt = structured.get("in_doubt") if isinstance(structured, dict) else None
    if instance.plugin_server is None or doubt is None or doubt is False:
        return
    from tranibor_contracts import arguments_sha256

    stated = str(doubt.get("reason") or "") if isinstance(doubt, dict) else ""
    reason = " ".join(stated.split())[:240] or "it gave no reason"
    if not quote:
        reason = "what it said is not kept: the call carried a file"
    raise EffectInDoubt(
        f"{instance.name}/{operation}: the server cannot tell whether it was done: {reason}",
        sent={
            "server": instance.name,
            "operation": operation,
            "reason": reason,
            "arguments_sha256": arguments_sha256(arguments),
        },
    )


def _carried_with_the_call(
    ctx: EffectContext, instance: OrgConnector, row: ConnectorOperation
) -> dict[str, str]:
    """The headers one `tools/call` of an effect carries, besides the connector's credentials.

    The W3C trace context of the action's run (ADR 0169 §6), so that the call is found in the remote
    system's logs; and, for a write, `Idempotency-Key`: the effect's own key, the same on every retry
    of this effect, which a server MAY honour (nothing here depends on it: ADR 0008 and the outpost's
    rules of ADR 0149 hold without it). A connector at an outpost is placed at a rendezvous that
    carries neither, and an action with no run has no trace."""
    from tranibor_core import telemetry

    from .services import outpost_writes

    if outpost_writes.at_an_outpost(instance):
        return {}
    headers = telemetry.propagation_headers(ctx.action.run_id) if ctx.action.run_id else {}
    if ctx.key is not None and row.access != "read":
        headers["Idempotency-Key"] = ctx.key
    return headers


def _delivery_through_an_outpost(ctx: EffectContext, instance: OrgConnector, row: ConnectorOperation) -> Any:
    """How this attempt delivers a write through an outpost (ADR 0149 §5-6), `None` for a read.

    The rule is read again here, as the policy is: a write whose row was opened under neither
    statement (edited behind the API) is delivered by nobody. The key is the effect's: when nothing
    that journals an effect plays it there is none, and the route places no write that carries none."""
    from .services import outpost_writes
    from .services.outpost_route import forgetting_write

    if not outpost_writes.is_write(instance, row):
        return None
    if not outpost_writes.said(instance, row):
        raise EffectRefused(
            f"{instance.name}/{row.name} is a write through an outpost whose rule says neither that it "
            "takes the platform's idempotency key (`platform_arguments`) nor that an in-doubt outcome "
            "is accepted for it (`in_doubt_accepted`): it is not delivered (ADR 0149 §6)"
        )
    delivery = outpost_writes.Delivery.of(instance, row, effect_key=ctx.key, doubts=len(ctx.doubts))
    if delivery.key is not None:
        # The answer waits at the rendezvous until this effect's outcome is durable: a retry that comes
        # before reads it there. Whoever records the outcome empties it, in the same transaction.
        ctx.once_durable.append(forgetting_write(instance, delivery.key))
    return delivery


async def _platform_arguments(
    ctx: EffectContext,
    instance: OrgConnector,
    operation: str,
    arguments: dict[str, Any],
    stated_by_the_rule: list[str] | None = None,
) -> dict[str, Any]:
    """What the PLATFORM fills (ADR 0052), after the agent's arguments were checked against the
    schema: what the operation's type or its plugin's server declares and, for a discovered tool, what
    the organisation's rule states (`stated_by_the_rule`, ADR 0149 §6). An agent does not choose them:
    - `action_key`: the action and the call, hashed — the same on every retry and at every delivery,
      another for another call;
    - `work_item_key`: the work item the action belongs to, when it has one."""
    import hashlib
    import json

    from .services.outpost_writes import platform_arguments_of

    names = platform_arguments_of(instance, operation, stated_by_the_rule)
    if not names:
        return {}
    # The platform's, never the agent's: what an agent wrote under these names is dropped first.
    for name in names:
        arguments.pop(name, None)
    filled: dict[str, Any] = {}
    if "action_key" in names:
        canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
        filled["action_key"] = hashlib.sha256(
            f"{ctx.action.id}:{operation}:{canonical}".encode()
        ).hexdigest()[:24]
    if "work_item_key" in names and ctx.action.work_item_id:
        from .db.models import WorkItem

        item = await ctx.session.get(WorkItem, ctx.action.work_item_id)
        if item is not None:
            filled["work_item_key"] = item.tracker_key
    return filled


async def _check(_ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """`check`: a condition, rendered with the results of the previous effects, that must be TRUE;
    otherwise the action fails, named by its `reason`, and what it had done is compensated. No third
    party system is touched: it is a control (a D+1 check, a closing), allowed by default.

    `verifier` (with `motif`) is the same effect under the name it had before S39-11: actions and
    workflows written with it keep running."""
    condition = str(params.get("condition", "")).strip().lower()
    reason = str(params.get("reason") or params.get("motif") or params.get("condition") or "")
    if condition not in {"true", "1", "yes", "oui"}:  # lang: fr-ok - `oui` kept for old workflows
        raise EffectRefused(f"check failed: {reason}")
    return {"ok": True, "reason": reason, "motif": reason}  # lang: fr-ok - `motif` kept one release


#: The namespace of the work item `work_item.file` files under one effect's key: replayed, the same id.
_FILED_NAMESPACE = uuid.UUID("5b1c8f8e-4a0e-4f37-9a43-0d6f0c1a9e21")


async def _file_work_item(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """`work_item.file` (ADR 0197): a work item filed in ANOTHER project of the organisation, through
    that project's tracker — internal, Jira, GitHub, GitLab or a plugin's — as a person's request is
    filed there. The target project must list the source among `accepts_items_from`: a workflow does
    not write into a project that did not open its door to it.

    Idempotent under the effect's key: the work item's id is derived from it, so an effect played again
    finds the one it filed. An external tracker's issue is created before that row: an activity that
    dies between the two files the issue again when it is played again (the window a person's request
    has too). The work item is not started: the target project's people or its start rules start it. Its
    labels, with `from:<source>`, route it at birth and reach an external tracker; its body says which work
    item filed it."""
    from tranibor_contracts import ActionStatus
    from tranibor_core.outside import item_is_outside

    from .db.models import WorkItem
    from .errors import ApiError
    from .rbac import SYSTEM
    from .schemas.tickets import WorkItemCreate
    from .services.definitions import project_config
    from .services.initiator import initiator
    from .services.tickets import create_work_item

    approved = {ActionStatus.APPROVED.value, ActionStatus.RUNNING.value, ActionStatus.AWAITING_EVIDENCE.value}
    if ctx.action.status not in approved:
        raise EffectRefused(
            f"work_item.file: the action is {ctx.action.status}, not approved — nothing is filed"
        )
    slug = str(params.get("project") or "").strip()
    title = str(params.get("title") or "").strip()
    if not slug or not title:
        raise EffectRefused("work_item.file needs a `project` and a `title`")
    target = (
        await ctx.session.execute(
            select(Project).where(Project.org_id == ctx.project.org_id, Project.slug == slug)
        )
    ).scalar_one_or_none()
    if target is None or target.id == ctx.project.id:
        raise EffectRefused(f"work_item.file: no other project `{slug}` in the organisation")
    if ctx.project.slug not in project_config(target).accepts_items_from:
        raise EffectRefused(
            f"work_item.file: the project `{slug}` does not accept work items from `{ctx.project.slug}` "
            "(its `accepts_items_from`)"
        )
    item_id = str(uuid.uuid5(_FILED_NAMESPACE, ctx.key or f"{ctx.action.id}:{slug}:{title}"))
    filed = await ctx.session.get(WorkItem, item_id)
    if filed is None:
        source = await ctx.session.get(WorkItem, ctx.action.work_item_id) if ctx.action.work_item_id else None
        origin = source.tracker_key if source is not None else ctx.action.id
        body = str(params.get("body") or "")
        trace = f"Filed by the action `{ctx.action.title}` of {ctx.project.slug} ({origin}), approved."
        labels = [str(label) for label in params.get("labels") or []][:20]
        # Its body was written by a step that read the source item (S112-06).
        stranger = source is not None and item_is_outside(source)
        try:
            filed = await create_work_item(
                ctx.session,
                SYSTEM,
                target,
                WorkItemCreate(
                    title=title[:500],
                    body=f"{body}\n\n{trace}".strip(),
                    labels=[*dict.fromkeys([*labels, f"from:{ctx.project.slug}"])],
                    start=False,
                ),
                canal="action",
                initiated_by=initiator("work_item", origin),
                item_id=item_id,
                outside=stranger,
            )
        except ApiError as refused:
            raise EffectRefused(f"work_item.file into `{slug}`: {refused.detail}") from refused
    return {"project": slug, "key": filed.tracker_key, "url": filed.url, "work_item_id": filed.id}


async def _update_tracker_item(ctx: EffectContext, params: dict[str, Any]) -> dict[str, Any]:
    """`tracker.update` (ADR 0232): fields and a note written on the action's OWN work item, through its
    project's tracker (Jira, GitHub, GitLab, Azure Boards, ServiceNow, a plugin's, an in-house
    tool's), with the adapter's own rules: ServiceNow writes its updatable fields only, never `priority`, and
    a note is a work note.

    `fields` goes through the adapter's `set_fields`, which writes the same values again harmlessly; the
    `note` through `upsert_status_comment` under a marker of the effect's key, so a replayed effect leaves
    one note. A field the tracker refuses refuses the action. An internal tracker holds the item in the
    platform already: nothing is written outside, and the effect says so. No compensation: a tracker keeps
    no earlier value to restore, so a workflow puts this effect last."""
    from tranibor_adapters.errors import ConfigurationError
    from tranibor_contracts import ActionStatus, wire

    from .db.models import WorkItem
    from .services.egress import egress_scope_for_org
    from .services.tickets import project_tracker

    approved = {ActionStatus.APPROVED.value, ActionStatus.RUNNING.value, ActionStatus.AWAITING_EVIDENCE.value}
    if ctx.action.status not in approved:
        raise EffectRefused(
            f"tracker.update: the action is {ctx.action.status}, not approved — nothing is written"
        )
    fields = params.get("fields") or {}
    if not isinstance(fields, dict):
        raise EffectRefused("tracker.update: `fields` is a mapping of a field's name to its value")
    note = str(params.get("note") or "").strip()
    if not fields and not note:
        raise EffectRefused("tracker.update needs `fields` or a `note`")
    item = await ctx.session.get(WorkItem, ctx.action.work_item_id) if ctx.action.work_item_id else None
    if item is None or item.project_id != ctx.project.id or not item.tracker_key:
        raise EffectRefused("tracker.update: the action has no work item of this project to write on")
    # An effect runs in the workers: a tracker whose address a person typed is checked as theirs.
    async with egress_scope_for_org(ctx.session, ctx.project.org_id, "workers", "tracker.update"):
        row, adapter = await project_tracker(ctx.session, ctx.project)
    written = {"key": item.tracker_key, "fields": sorted(str(name) for name in fields), "note": bool(note)}
    if adapter is None:
        return {**written, "tracker": "internal", "written": False}
    try:
        if fields:
            await adapter.set_fields(item.tracker_key, {str(name): value for name, value in fields.items()})
        if note:
            await adapter.upsert_status_comment(
                item.tracker_key, note[:8000], wire.marker(f"action:{ctx.key or ctx.action.id}")
            )
    except ConfigurationError as refused:
        raise EffectRefused(f"tracker.update on {item.tracker_key}: {refused}") from refused
    return {**written, "tracker": row.type if row is not None else "internal", "written": True}


def reset() -> None:
    """For tests: only the core's effects remain."""
    _EFFECTS.clear()
    _POLICIES.clear()
    _EFFECTS["connector.call"] = _connector_call
    _EFFECTS["work_item.file"] = _file_work_item
    _POLICIES["work_item.file"] = "approval"
    _EFFECTS["tracker.update"] = _update_tracker_item
    _POLICIES["tracker.update"] = "approval"
    _EFFECTS["check"] = _check
    _POLICIES["check"] = "allowed"
    _EFFECTS["verifier"] = _check  # lang: fr-ok - alias for actions written before S39-11
    _POLICIES["verifier"] = "allowed"  # lang: fr-ok - alias for actions written before S39-11


reset()

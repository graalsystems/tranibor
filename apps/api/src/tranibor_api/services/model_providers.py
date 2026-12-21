# SPDX-License-Identifier: Apache-2.0
"""Model providers declared in the console (ADR 0258): declaring, sealing the key, testing.

The key is typed through its own route, sealed at once under the deployment's key (ADR 0058) and never
read back by anything but `open_key`, which only the platform's own call sites use to build an adapter.
Nothing here puts a key in an answer, a log line, an audit row or `last_error`.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.production import is_production
from tranibor_core.provider_routes import route_prefixes
from tranibor_core.redaction import remember_secret

from ..config import get_settings
from ..db.models import ModelCatalogueRow, ModelProviderRow
from ..errors import ApiError, conflict, not_found, unprocessable
from ..schemas.providers import (
    ModelProvider,
    ModelProviderAccount,
    ModelProviderKey,
    ModelProviderTest,
)
from ..secret_store import (
    NO_KEY_MESSAGE,
    Sealed,
    SecretStoreUnavailable,
    active_key_wrapper,
    open_sealed,
    seal,
)
from .gateway import deployment_gateway

#: The pseudo-organisation of the envelope's additional data for a platform provider. An organisation id
#: is a UUID, so no organisation's sealed key can be moved onto it.
PLATFORM_SCOPE = "platform"
OPENROUTER_HOST = "openrouter.ai"
NEEDS_BASE_URL = {"litellm", "openai-compatible", "direct"}
#: What each kind's adapter reads today (ADR 0060); a test narrows it to what it observed.
KIND_CAPABILITIES: dict[str, list[str]] = {
    "litellm": ["list_models", "virtual_keys", "hard_budget", "spend_readback", "teams", "pricing"],
    "openai-compatible": ["list_models"],
    "openrouter": ["list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"],
    "direct": ["list_models"],
}


def provider_conflict(code: str, detail: str, *, entries: list[str] | None = None) -> ApiError:
    """A 409 whose body names its `code` (the contract's `ModelProviderConflict`)."""
    extra: dict[str, Any] = {"code": code}
    if entries is not None:
        extra["entries"] = entries
    return conflict(detail, extra=extra)


def level_of(row: ModelProviderRow) -> str:
    return "platform" if row.org_id is None else "organisation"


def status_of(row: ModelProviderRow) -> str:
    if not row.enabled:
        return "disabled"
    if row.key_version == 0 or row.ciphertext is None:
        return "no_key"
    return row.test_status


def host_of(kind: str, base_url: str | None) -> str | None:
    if kind == "openrouter":
        return OPENROUTER_HOST
    return urlparse(base_url).hostname if base_url else None


def check_declaration(kind: str, base_url: str | None) -> str | None:
    """The base URL to keep (normalised), or a 422 naming what is wrong."""
    if kind == "openrouter":
        if base_url:
            raise unprocessable("`openrouter` has a fixed host: leave `base_url` empty")
        return None
    if kind in NEEDS_BASE_URL and not base_url:
        raise unprocessable(f"`{kind}` needs a `base_url`")
    parsed = urlparse(base_url or "")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise unprocessable("`base_url` must be an http(s) address with a host")
    if parsed.username or parsed.password:
        raise unprocessable("`base_url` must not carry credentials: the key is typed apart")
    return (base_url or "").rstrip("/")


def refuse_direct(kind: str) -> None:
    """The `direct` provider hands out the key it was given: no key per run, no cap (ADR 0109)."""
    if kind == "direct" and is_production(get_settings().env):
        raise provider_conflict(
            "direct_refused",
            "a `direct` provider is refused in this environment: it measures no cost and enforces no cap. "
            "Use `litellm` or `openrouter`.",
        )


def to_dto(
    row: ModelProviderRow, *, show_address: bool = True, model_count: int | None = None
) -> ModelProvider:
    return ModelProvider(
        name=row.name,
        display_name=row.display_name,
        kind=row.kind,
        level=level_of(row),
        base_url=row.base_url if show_address else None,
        enabled=row.enabled,
        status=status_of(row),
        key=ModelProviderKey(
            set=row.key_version > 0 and row.ciphertext is not None,
            set_at=row.key_set_at,
            set_by=row.key_set_by,
        ),
        capabilities=list(row.capabilities or []),
        egress_host=row.egress_host,
        last_error=row.last_error,
        last_tested_at=row.last_tested_at,
        model_count=model_count,
        served_through="gateway" if row.served_through == "gateway" else "direct",
        account=ModelProviderAccount.model_validate(row.account) if row.account else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _scope(row: ModelProviderRow) -> str:
    return row.org_id or PLATFORM_SCOPE


def _envelope_name(name: str) -> str:
    return f"provider/{name}/key"


def set_key(row: ModelProviderRow, value: str, actor: str | None) -> None:
    """Seal `value` into the row, replacing any earlier key. 409 when the deployment holds no key."""
    wrapper = active_key_wrapper()
    if wrapper is None:
        raise conflict(NO_KEY_MESSAGE)
    version = row.key_version + 1
    try:
        sealed = seal(value, wrapper, _scope(row), _envelope_name(row.name), version)
    except SecretStoreUnavailable as refusal:
        raise conflict(str(refusal)) from refusal
    row.ciphertext, row.nonce = sealed.ciphertext, sealed.nonce
    row.wrapped_dek, row.dek_nonce, row.kek_id = sealed.wrapped_dek, sealed.dek_nonce, sealed.kek_id
    row.key_version, row.key_set_at, row.key_set_by = version, utcnow(), actor
    row.test_status, row.last_error, row.last_tested_at = "untested", None, None
    remember_secret(value)


def clear_key(row: ModelProviderRow) -> None:
    row.ciphertext = row.nonce = row.wrapped_dek = row.dek_nonce = row.kek_id = None
    row.key_set_at = row.key_set_by = None
    row.test_status, row.last_error, row.last_tested_at = "untested", None, None
    # The version is kept: a later key never reuses an envelope's additional data.


def open_key(row: ModelProviderRow) -> str | None:
    """The key, for the platform's own call sites; `None` when none is set."""
    if row.ciphertext is None or row.nonce is None or row.wrapped_dek is None or row.dek_nonce is None:
        return None
    wrapper = active_key_wrapper()
    if wrapper is None:
        raise SecretStoreUnavailable(NO_KEY_MESSAGE)
    assert row.kek_id is not None
    sealed = Sealed(row.ciphertext, row.nonce, row.wrapped_dek, row.dek_nonce, row.kek_id)
    return open_sealed(sealed, wrapper, _scope(row), _envelope_name(row.name), row.key_version)


async def rewrap(session: AsyncSession, wrapper: Any) -> int:
    """Re-wrap every provider's data key under the wrapper's active key (after a rotation, ADR 0058)."""
    changed = 0
    rows = (
        await session.execute(select(ModelProviderRow).where(ModelProviderRow.ciphertext.is_not(None)))
    ).scalars()
    for row in rows:
        if row.kek_id == wrapper.active_id:
            continue
        value = open_key(row)
        assert value is not None
        sealed = seal(value, wrapper, _scope(row), _envelope_name(row.name), row.key_version)
        row.ciphertext, row.nonce = sealed.ciphertext, sealed.nonce
        row.wrapped_dek, row.dek_nonce, row.kek_id = sealed.wrapped_dek, sealed.dek_nonce, sealed.kek_id
        changed += 1
    return changed


def build_gateway(row: ModelProviderRow, key: str) -> Any:
    """The adapter a test calls (the seam the tests replace). `openrouter` has its own adapter (S91-22)."""
    from tranibor_adapters.gateway.litellm import LiteLlmGateway
    from tranibor_adapters.gateway.openai_compatible import OpenAiCompatibleGateway
    from tranibor_adapters.gateway.openrouter import OpenRouterGateway

    if row.kind == "openrouter":  # the host is fixed by the kind: no base URL to type
        return OpenRouterGateway(key)
    assert row.base_url is not None
    if row.kind == "litellm":
        return LiteLlmGateway(row.base_url, key)
    return OpenAiCompatibleGateway(row.base_url, api_key=key)


def served_through_of(row: ModelProviderRow, gateway_models: Iterable[str]) -> str:
    """`gateway` when the deployment's gateway serves this provider's route (ADR 0350 §1), else `direct`.

    A route is recognised by the literal wildcard `<prefix>/*` **or** by at least one listed model named
    `<prefix>/…`, for a prefix of the provider's kind. The second form is the one a real gateway shows: the
    spike (S106-01) found that it never lists a wildcard route as a wildcard, only the `<prefix>/<id>` names
    of its own bundled price map. A gateway that lists nothing under the prefix is read as not serving it.
    Only a platform-level provider can be served that way: an organisation's own is always `direct`.
    Pure: the gateway's names are an argument."""
    if row.org_id is not None:
        return "direct"
    prefixes = route_prefixes(row.kind)
    if not prefixes:
        return "direct"
    for name in gateway_models:
        head, sep, rest = name.partition("/")
        if sep and head in prefixes and rest:
            return "gateway"
    return "direct"


def served_prefixes_of(row: ModelProviderRow, gateway_models: Iterable[str]) -> list[str]:
    """Which of the provider kind's route prefixes the gateway lists (`<prefix>/…`, wildcard included), in the
    table's order. A provider is served when any is (`served_through_of`); an entry under a prefix that is not
    in this list is refused as unusable (S106-21). Pure."""
    if row.org_id is not None:
        return []
    heads = {name.partition("/")[0] for name in gateway_models if name.partition("/")[2]}
    return [prefix for prefix in route_prefixes(row.kind) if prefix in heads]


async def _read_served_through(row: ModelProviderRow) -> tuple[str, list[str]]:
    """Ask the deployment's gateway which routes it declares; an unreachable gateway serves nothing."""
    if row.org_id is not None or not route_prefixes(row.kind):
        return "direct", []
    gateway = deployment_gateway()
    try:
        names = [m.model_name for m in await gateway.list_models()]
        return served_through_of(row, names), served_prefixes_of(row, names)
    except Exception:
        return "direct", []
    finally:
        close = getattr(gateway, "aclose", None)
        if close is not None:
            with contextlib.suppress(Exception):  # closing a client is not a reason to fail a test
                await close()


async def _read_account(gateway: Any) -> dict[str, Any] | None:
    """What the adapter says of the account behind the key, kept to the contract's four keys; `None` when it
    has no such call or the call failed (a test never fails for it)."""
    read = getattr(gateway, "account", None)
    if read is None:
        return None
    try:
        said = await read()
    except Exception:
        return None
    if not isinstance(said, dict):
        return None
    return {key: said.get(key) for key in ModelProviderAccount.model_fields}


async def run_test(row: ModelProviderRow) -> ModelProviderTest:
    """Call the provider once with its key and record what came back. A refusal never carries the key."""
    key = open_key(row)
    now = utcnow()
    result: ModelProviderTest
    if key is None:
        result = ModelProviderTest(ok=False, capabilities=[], error="no key is set")
    else:
        gateway = build_gateway(row, key)
        started = time.monotonic()
        try:
            probe = await gateway.test()
            if probe.get("ok"):
                account = await _read_account(gateway)
                if account is not None:
                    row.account = account
            result = ModelProviderTest(
                ok=bool(probe.get("ok")),
                capabilities=sorted(getattr(gateway, "capabilities", [])),
                model_count=probe.get("models"),
                latency_ms=int((time.monotonic() - started) * 1000),
                error=None if probe.get("ok") else "the provider lists no model",
            )
        except Exception as failure:
            text = str(failure).replace(key, "[redacted]")
            result = ModelProviderTest(ok=False, capabilities=[], error=text[:300] or type(failure).__name__)
        finally:
            close = getattr(gateway, "aclose", None)
            if close is not None:
                await close()
    row.test_status = "ok" if result.ok else "error"
    row.last_error, row.last_tested_at = result.error, now
    row.capabilities = result.capabilities if result.ok else row.capabilities
    if key is not None and result.ok:
        row.served_through, row.served_prefixes = await _read_served_through(row)
    return result


async def visible_provider(session: AsyncSession, org_id: str, name: str) -> ModelProviderRow | None:
    """The provider `name` as an organisation sees it: its own or the platform's."""
    return (
        await session.execute(
            select(ModelProviderRow).where(
                ModelProviderRow.name == name,
                or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == org_id),
            )
        )
    ).scalar_one_or_none()


async def provider_to_read(session: AsyncSession, org_id: str, name: str) -> ModelProviderRow:
    """The provider `name` when it can be read now: visible, enabled, with a key and a last test that did
    not fail. Otherwise 404 (unknown) or 409 naming it, in the words of `provider_for_model`."""
    row = await visible_provider(session, org_id, name)
    if row is None:
        raise not_found("Provider", name)
    state = status_of(row)
    if state in {"disabled", "no_key", "error"}:
        why = {"disabled": "is disabled", "no_key": "has no key", "error": "failed its last test"}[state]
        raise conflict(f"the provider `{name}` {why}: its models are not read")
    return row


def serves_through_gateway(row: ModelProviderRow) -> bool:
    """Whether the deployment's gateway serves this provider's models (ADR 0350 §1). The one reading: the
    policy the resolver is told (`provider_standing`) and `session_gateway` both ask it."""
    return row.served_through == "gateway"


def listed_prefixes(row: ModelProviderRow) -> tuple[str, ...] | None:
    """The route prefixes the gateway listed for a gateway-served provider, `None` when it is not served. A
    provider served before the prefixes were recorded (`served_prefixes` null) is taken as serving only the
    kind's first prefix, which is all a gateway could serve then: the zero-retention route is not assumed."""
    if not serves_through_gateway(row):
        return None
    if row.served_prefixes is None:
        return route_prefixes(row.kind)[:1]
    return tuple(str(prefix) for prefix in row.served_prefixes)


async def provider_standing(
    session: AsyncSession, org_id: str, names: Iterable[str]
) -> dict[str, tuple[bool, str, tuple[str, ...] | None]]:
    """For each provider an organisation's catalogue entries name and that it sees: whether the deployment's
    gateway serves it, its standing (`ok`, `untested`, `disabled`, `no_key`, `error`), the route prefixes the
    gateway lists for it (`None` when it is not served). A name absent from
    the answer no longer exists. This is what a `CatalogueEntry` is told, so that the pure resolver, the
    usable list and the conversations judge a gateway-served entry by one rule."""
    wanted = set(names)
    if not wanted:
        return {}
    rows = (
        (
            await session.execute(
                select(ModelProviderRow).where(
                    ModelProviderRow.name.in_(wanted),
                    or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == org_id),
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.name: (serves_through_gateway(row), status_of(row), listed_prefixes(row)) for row in rows}


async def entries_using(session: AsyncSession, name: str, org_id: str | None = None) -> list[str]:
    """The catalogue entries that name the provider: one organisation's (`org_id`, by model name), or,
    from the platform's view (`org_id` None), every organisation's (`organisation/model`)."""
    from ..db.models import Organization

    query = (
        select(Organization.slug, ModelCatalogueRow.model_name)
        .join(Organization, Organization.id == ModelCatalogueRow.org_id)
        .where(ModelCatalogueRow.provider_name == name)
        .order_by(Organization.slug, ModelCatalogueRow.model_name)
    )
    if org_id is not None:
        query = query.where(ModelCatalogueRow.org_id == org_id)
    rows = (await session.execute(query)).all()
    return [model if org_id is not None else f"{slug}/{model}" for slug, model in rows]


async def model_counts(session: AsyncSession, names: list[str], org_id: str | None = None) -> dict[str, int]:
    """How many catalogue entries name each provider: one organisation's (`org_id`), or, from the
    platform's view (`org_id` None), every organisation's."""
    if not names:
        return {}
    query = (
        select(ModelCatalogueRow.provider_name, func.count())
        .where(ModelCatalogueRow.provider_name.in_(names))
        .group_by(ModelCatalogueRow.provider_name)
    )
    if org_id is not None:
        query = query.where(ModelCatalogueRow.org_id == org_id)
    rows = await session.execute(query)
    return {name: count for name, count in rows.all() if name is not None}


async def provider_for_model(
    session: AsyncSession, org_id: str, model: str, *, settling: bool = False
) -> ModelProviderRow | None:
    """The provider a model runs through, or `None` for an entry that names none (the legacy gateway).

    An entry that names a provider runs through that one and no other: a provider that is gone, disabled,
    without a key or whose last test failed refuses the run, naming it (ADR 0258 §5).
    """
    name = (
        await session.execute(
            select(ModelCatalogueRow.provider_name).where(
                ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
            )
        )
    ).scalar_one_or_none()
    if name is None:
        return None
    row = await visible_provider(session, org_id, name)
    if row is None:
        raise conflict(f"`{model}` is served by the provider `{name}`, which no longer exists")
    state = status_of(row)
    if (
        settling
    ):  # closing a key: read its spend and revoke it where it was minted, even when the provider is off
        return row
    if state in {"disabled", "no_key", "error"}:
        why = {"disabled": "is disabled", "no_key": "has no key", "error": "failed its last test"}[state]
        raise conflict(
            f"`{model}` is served by the provider `{name}`, which {why}; the run does not fall to another"
        )
    return row

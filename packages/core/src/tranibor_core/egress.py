# SPDX-License-Identifier: Apache-2.0
"""An organisation's egress allowlist, as a pure matcher (S39-22, ADR 0066).

Three layers decide whether the platform may call a host for a tenant:
0. the **organisation's network bounds** (ADR 0070, amended): its policy ceiling's `network` deny
   list (with the instance's) and allowed set. A deny always wins, over an opened host too, in
   every mode: the mode below governs the list, not the bounds;
1. the **organisation's list** (`org_egress_rules`, decided in the app by its administrator);
2. the **deployment ceiling** (`TRANIBOR_EGRESS_CEILING`, what the operator says the cluster's
   network lets through, per pod family) — an `outside` host is refused before it is sent, with
   a message naming the platform change, instead of a silent timeout;
3. the cluster's own network policy, which this module cannot see.

This module does no I/O: the rules are loaded by the API and put in a context variable, which the
guarded HTTP transport (`tranibor_adapters.http.egress`) reads on every request.
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from .errors import TraniborError

#: The pod families that make an outbound call for a tenant.
FAMILIES: tuple[str, ...] = ("api", "workers", "runners")
LIVE_STATUSES: tuple[str, ...] = ("requested", "allowed")
DEFAULT_PORTS: tuple[int, ...] = (443,)

Mode = Literal["enforce", "warn", "off"]
MODES: tuple[str, ...] = ("enforce", "warn", "off")
OrgState = Literal["allowed", "requested", "absent"]
CeilingState = Literal["open", "outside", "unknown"]
Reason = Literal["org_absent", "org_requested", "ceiling_outside", "no_policy_in_context", "network_policy"]


def normalize_host(raw: str, *, allow_wildcard: bool = False) -> str:
    """Lowercase, IDNA-encoded, no trailing dot. `*.` is allowed as the leftmost label only.

    An IP literal is kept as written. Raises `ValueError` on anything that is not a host."""
    host = raw.strip().lower().rstrip(".")
    if not host:
        raise ValueError("an empty host")
    wildcard = host.startswith("*.")
    if wildcard:
        if not allow_wildcard:
            raise ValueError(f"`{raw}`: a wildcard is not allowed here")
        host = host[2:]
    if is_ip(host):
        if wildcard:
            raise ValueError(f"`{raw}`: a wildcard does not apply to an IP address")
        return host
    if any(c in host for c in "*/@: "):
        raise ValueError(f"`{raw}` is not a host name")
    try:
        encoded = host.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise ValueError(f"`{raw}` is not a valid host name") from error
    return f"*.{encoded}" if wildcard else encoded


def is_ip(host: str) -> bool:
    """Whether a host is written as an IP address, brackets or not."""
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def host_matches(pattern: str, host: str) -> bool:
    """`*.x.y` matches `a.x.y` and `a.b.x.y`, never `x.y` nor `evilx.y`; anything else is exact.

    `host` may itself be a `*.` pattern (a connector that reaches every subdomain of a domain): it
    is then covered only by an equal pattern, or by a wider wildcard."""
    if pattern.startswith("*."):
        suffix = pattern[1:]
        if host.startswith("*."):
            return host[1:].endswith(suffix)
        return host.endswith(suffix) and len(host) > len(suffix)
    return pattern == host


@dataclass(frozen=True, slots=True)
class AllowedRule:
    """One live rule of the organisation's list."""

    host: str
    ports: tuple[int, ...] = DEFAULT_PORTS
    used_by: tuple[str, ...] = ("api",)

    def covers(self, host: str, port: int, family: str) -> bool:
        return family in self.used_by and port in self.ports and host_matches(self.host, host)


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the three-layer check says about one `(host, port, family)`."""

    host: str
    port: int
    family: str
    org: OrgState
    ceiling: CeilingState

    @property
    def ok(self) -> bool:
        return self.org == "allowed" and self.ceiling != "outside"

    @property
    def reason(self) -> Reason | None:
        if self.org == "absent":
            return "org_absent"
        if self.org == "requested":
            return "org_requested"
        if self.ceiling == "outside":
            return "ceiling_outside"
        return None


class EgressRefusedError(TraniborError):
    """The platform would have called a host its organisation has not opened (or the deployment's
    ceiling excludes, or the organisation's network bounds refuse)."""

    def __init__(
        self,
        host: str,
        port: int,
        family: str,
        reason: Reason,
        org: str = "",
        detail: str = "",
        allowed_for: tuple[str, ...] = (),
    ) -> None:
        self.host = host
        self.port = port
        self.family = family
        self.reason = reason
        self.org = org
        #: for `network_policy`: what refused it (`denied:<pattern>`, `not_allowed`)
        self.detail = detail
        #: for `org_absent`: the other families an `allowed` rule opens this host and port to (#2835)
        self.allowed_for = allowed_for
        super().__init__(refusal_message(host, port, family, reason, org, detail, allowed_for))


def refusal_message(
    host: str,
    port: int,
    family: str,
    reason: Reason,
    org: str = "",
    detail: str = "",
    allowed_for: tuple[str, ...] = (),
) -> str:
    where = f"organisation {org}" if org else "this organisation"
    target = f"{host}:{port}" if port != 443 else host
    if reason == "org_absent" and allowed_for:
        # The host IS open, for other pod families: "not allowed" would send the administrator to a
        # rule that already reads `allowed` (#2835). Name the family its `used_by` lacks.
        return (
            f"egress refused: `{target}` is allowed in {where} for {', '.join(allowed_for)} but not for "
            f"{family} (used_by) — an administrator adds {family} to the rule's `used_by` in /admin/egress"
        )
    if reason == "network_policy":
        return (
            f"egress refused: `{target}` is refused by the network policy of {where} "
            f"({detail or 'denied'}) — an administrator changes its network access on the "
            "Administration page"
        )
    if reason == "org_requested":
        return (
            f"egress refused: `{target}` is requested in {where} but not approved yet — an "
            "administrator decides it in /admin/egress"
        )
    if reason == "ceiling_outside":
        return (
            f"egress refused: `{target}` is outside the platform's declared network for the {family} "
            "(ceiling) — the platform team must open it, see /admin/egress for the change"
        )
    if reason == "no_policy_in_context":
        return f"egress refused: no egress policy in context for a call to `{target}` (a bug: report it)"
    return (
        f"egress refused: `{target}` is not allowed in {where} — an administrator allows it in /admin/egress"
    )


@dataclass(frozen=True, slots=True)
class NetworkBounds:
    """The organisation's network bounds (ADR 0070): its ceiling's allowed set (`None` = no cap) and
    the deny lists of the ceiling and the instance, in the host patterns of `tranibor_core.network`."""

    allow: tuple[str, ...] | None = None
    deny: tuple[str, ...] = ()

    def refusal(self, host: str) -> str | None:
        """Why the bounds refuse a call to `host` (`denied:<p>`, `not_allowed`), or `None`. A `*.`
        host (a rule, a connector reaching every subdomain) is refused when a deny covers it."""
        from .network import covered, outside, platform_allowed

        if host.startswith("*."):
            if (hit := covered(host, self.deny)) is not None:
                return f"denied:{hit}"
            return "not_allowed" if outside([host], self.allow) else None
        ok, why = platform_allowed(host, self.allow, self.deny)
        return None if ok else why


@dataclass(frozen=True, slots=True)
class EgressPolicy:
    """The organisation's allowlist for one pod family, a ceiling, the enforcement mode, and the
    organisation's network bounds (ADR 0070), which every mode enforces."""

    org: str = ""
    rules: tuple[AllowedRule, ...] = ()
    #: rules still waiting for a decision (they colour the verdict, they never allow)
    requested: tuple[AllowedRule, ...] = ()
    #: family -> host patterns; an empty or absent family is unknown (not checked)
    ceiling: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    mode: Mode = "enforce"
    bounds: NetworkBounds | None = None

    def verdict(self, host: str, port: int = 443, family: str = "api") -> Verdict:
        host = normalize_host(host, allow_wildcard=True)
        if any(rule.covers(host, port, family) for rule in self.rules):
            org: OrgState = "allowed"
        elif any(rule.covers(host, port, family) for rule in self.requested):
            org = "requested"
        else:
            org = "absent"
        patterns = tuple(self.ceiling.get(family, ()))
        if not patterns:
            ceiling: CeilingState = "unknown"
        else:
            ceiling = "open" if any(host_matches(p, host) for p in patterns) else "outside"
        return Verdict(host, port, family, org, ceiling)

    def check(self, host: str, port: int = 443, family: str = "api", origin: str = "") -> Verdict:
        """Raises `EgressRefusedError` in `enforce`; logs and passes in `warn`; passes in `off`. The
        network bounds come first and refuse in every mode: a deny always wins."""
        if self.bounds is not None:
            name = normalize_host(host, allow_wildcard=True)
            if (why := self.bounds.refusal(name)) is not None:
                raise EgressRefusedError(name, port, family, "network_policy", self.org, why)
        verdict = self.verdict(host, port, family)
        if verdict.ok or self.mode == "off":
            return verdict
        reason = verdict.reason
        assert reason is not None
        if self.mode == "warn":
            _log_would_refuse(verdict, origin, reason, self.org)
            return verdict
        allowed_for = self.allowed_for(verdict.host, port, family) if reason == "org_absent" else ()
        raise EgressRefusedError(host, port, family, reason, self.org, allowed_for=allowed_for)

    def allowed_for(self, host: str, port: int, family: str) -> tuple[str, ...]:
        """The OTHER families an `allowed` rule opens `(host, port)` to: a host refused to `family` that
        one of them covers is a `used_by` too narrow, not a host nobody opened (#2835)."""
        host = normalize_host(host, allow_wildcard=True)
        return tuple(
            other
            for other in FAMILIES
            if other != family and any(rule.covers(host, port, other) for rule in self.rules)
        )


def _log_would_refuse(verdict: Verdict, origin: str, reason: str, org: str) -> None:
    import structlog

    structlog.get_logger("tranibor.egress").warning(
        "egress.would_refuse",
        host=verdict.host,
        port=verdict.port,
        family=verdict.family,
        reason=reason,
        origin=origin,
        org=org,
    )


def default_mode(explicit: str | None = None) -> Mode:
    """`TRANIBOR_EGRESS_MODE`, else `enforce` — and `warn` under `TRANIBOR_FAKES=1`, so the fakes
    suites need no rules."""
    value = (explicit or os.environ.get("TRANIBOR_EGRESS_MODE", "")).strip().lower()
    if value in MODES:
        return value  # type: ignore[return-value]
    return "warn" if os.environ.get("TRANIBOR_FAKES", "").strip() in ("1", "true", "yes") else "enforce"


@dataclass(frozen=True, slots=True)
class EgressScope:
    policy: EgressPolicy
    family: str
    origin: str = ""


_SCOPE: ContextVar[EgressScope | None] = ContextVar("tranibor_egress_scope", default=None)


def current_scope() -> EgressScope | None:
    return _SCOPE.get()


def push_scope(policy: EgressPolicy, family: str = "api", origin: str = "") -> Token[EgressScope | None]:
    """`use_policy` for a block too long to indent: pair it with `pop_scope` in a `finally`."""
    return _SCOPE.set(EgressScope(policy, family, origin))


def pop_scope(token: Token[EgressScope | None]) -> None:
    _SCOPE.reset(token)


@contextmanager
def use_policy(policy: EgressPolicy, family: str = "api", origin: str = "") -> Iterator[EgressScope]:
    """Every guarded outbound call made inside the block is checked against `policy`."""
    scope = EgressScope(policy, family, origin)
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


#: When this process last called a host under an organisation's rule: (organisation, the rule's host) -> when.
#: Memory only, and one entry a rule at most: the API and the workers write it down from time to time
#: (`take_calls`), so that a call never waits for the database, nor fails with it.
_CALLS: dict[tuple[str, str], datetime] = {}


def note_call(scope: EgressScope, host: str, port: int = 443) -> None:
    """A call the policy let through is about to leave: remember when, for each rule that opens it."""
    name, now = normalize_host(host, allow_wildcard=True), datetime.now(UTC)
    for rule in scope.policy.rules:
        if rule.covers(name, port, scope.family):
            _CALLS[scope.policy.org, rule.host] = now


def take_calls() -> dict[tuple[str, str], datetime]:
    """What `note_call` remembered since the last time, forgotten here."""
    taken = dict(_CALLS)
    _CALLS.clear()
    return taken


def put_back_calls(calls: Mapping[tuple[str, str], datetime]) -> None:
    """Remember again what `take_calls` gave and nobody could write down; a later call noted since wins."""
    for key, at in calls.items():
        _CALLS[key] = max(at, _CALLS.get(key, at))


def check_current(host: str, port: int = 443) -> None:
    """The host pre-check for a call that cannot go through the guarded transport (a subprocess)."""
    scope = _SCOPE.get()
    if scope is None:
        if default_mode() == "enforce":
            raise EgressRefusedError(normalize_host(host), port, "api", "no_policy_in_context")
        return
    scope.policy.check(host, port, scope.family, scope.origin)
    note_call(scope, host, port)


def ceiling_from(raw: Mapping[str, Iterable[str]] | None) -> dict[str, tuple[str, ...]]:
    """A ceiling read from configuration: unknown families are dropped, patterns normalised."""
    out: dict[str, tuple[str, ...]] = {}
    for family, patterns in (raw or {}).items():
        if family in FAMILIES:
            out[family] = tuple(normalize_host(p, allow_wildcard=True) for p in patterns)
    return out


#: Configuration fields that hold a URL, in connectors and knowledge sources.
URL_FIELDS: tuple[str, ...] = ("url", "base_url", "graph_url", "login_url", "api_url")


def host_port_of(url: object) -> tuple[str, int] | None:
    """The `(host, port)` an `http(s)` URL points to, or `None` for anything else."""
    from urllib.parse import urlsplit

    if not isinstance(url, str) or "://" not in url:
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port or (80 if parts.scheme == "http" else 443)
        host = normalize_host(parts.hostname or "")
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    return host, port


#: The mail protocols a server's `egress.mail_fields` may name (ADR 0395), each with its one port.
MAIL_SCHEMES: Mapping[str, int] = {"imaps": 993, "smtps": 465, "smtp": 587}
#: The ports of mail. A field meant for HTTPS never opens one, and nothing ever opens 25.
MAIL_PORTS: frozenset[int] = frozenset({25, *MAIL_SCHEMES.values()})
_MAIL_ADDRESS = re.compile(r"(imaps|smtps|smtp)://(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]+))?")
_MAIL_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_MAIL_REFUSAL = (
    "a mail server's address is `imaps://host[:993]`, `smtps://host[:465]` or `smtp://host:587`, "
    "in lower case (an international name in its `xn--` form), with no user, password or path"
)


def mail_host_port_of(value: object) -> tuple[str, int]:
    """The `(host, port)` of a mail server's address, an IPv6 one without its brackets.

    Only the plain form is read: what the network rule opens must be what the server connects to. Raises
    `ValueError` with the three forms on anything else, and never repeats the value, which may hold a
    password."""
    found = _MAIL_ADDRESS.fullmatch(value) if isinstance(value, str) else None
    if found is None:
        raise ValueError(_MAIL_REFUSAL)
    scheme, host, written = found.groups()
    port = MAIL_SCHEMES[scheme]
    # `smtp://` without a port means 25 by custom, which stays closed: 587 is written out.
    if (written is None and scheme == "smtp") or (written is not None and written != str(port)):
        raise ValueError(_MAIL_REFUSAL)
    if host.startswith("["):
        host = host[1:-1]
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise ValueError(_MAIL_REFUSAL) from None
    elif not is_ip(host):
        labels = host.split(".")
        # A last label that starts with a digit is no name: `127.1` or `0x7f000001` resolve to addresses.
        if len(host) > 253 or not all(map(_MAIL_LABEL.fullmatch, labels)) or not labels[-1][0].isalpha():
            raise ValueError(_MAIL_REFUSAL)
    return host, port


def hosts_of_config(
    config: Mapping[str, object], defaults: Mapping[str, object] | None = None
) -> list[tuple[str, int]]:
    """The hosts the URL-shaped fields of a connector's or source's configuration point to; a field
    left out falls back to the type's declared default. A field holding a list of URLs gives each
    one's host (ADR 0089): read as one value, a list yielded no host at all."""
    found: list[tuple[str, int]] = []
    for name in URL_FIELDS:
        value = config.get(name) or (defaults or {}).get(name)
        for url in value if isinstance(value, (list, tuple)) else [value]:
            hp = host_port_of(url)
            if hp and hp not in found:
                found.append(hp)
    return found

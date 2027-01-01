# SPDX-License-Identifier: Apache-2.0
"""The organisation's egress matcher (S39-22a, ADR 0066): pure, no I/O."""

from __future__ import annotations

import pytest
from tranibor_core.egress import (
    AllowedRule,
    EgressPolicy,
    EgressRefusedError,
    ceiling_from,
    check_current,
    current_scope,
    default_mode,
    host_matches,
    mail_host_port_of,
    normalize_host,
    use_policy,
)


def _policy(*rules: AllowedRule, ceiling=None, mode="enforce", requested=()) -> EgressPolicy:
    return EgressPolicy(
        org="northwind", rules=rules, requested=tuple(requested), ceiling=ceiling or {}, mode=mode
    )


def test_wildcard_matches_subdomains_only() -> None:
    assert host_matches("*.notion.com", "mcp.notion.com")
    assert host_matches("*.notion.com", "a.b.notion.com")
    assert not host_matches("*.notion.com", "notion.com")
    assert not host_matches("*.notion.com", "evilnotion.com")
    assert not host_matches("*.notion.com", "notion.com.evil.test")
    assert host_matches("mcp.notion.com", "mcp.notion.com")
    assert not host_matches("mcp.notion.com", "x.mcp.notion.com")


def test_normalisation_lowercases_and_idna_encodes() -> None:
    assert normalize_host(" MCP.Notion.COM. ") == "mcp.notion.com"
    assert normalize_host("bücher.example") == "xn--bcher-kva.example"
    assert normalize_host("*.Example.com", allow_wildcard=True) == "*.example.com"
    assert normalize_host("10.0.0.7") == "10.0.0.7"
    for bad in ("*.example.com", "a/b", "user@host", "a b", "", "host:8080"):
        with pytest.raises(ValueError):
            normalize_host(bad)
    with pytest.raises(ValueError):
        normalize_host("*.10.0.0.7", allow_wildcard=True)


def test_ports_and_families_must_match() -> None:
    policy = _policy(AllowedRule("mcp.example.test", (443, 8443), ("api",)))
    assert policy.verdict("mcp.example.test", 443, "api").ok
    assert policy.verdict("mcp.example.test", 8443, "api").ok
    assert policy.verdict("mcp.example.test", 80, "api").org == "absent"
    assert policy.verdict("mcp.example.test", 443, "workers").org == "absent"


def test_requested_is_not_allowed() -> None:
    rule = AllowedRule("mcp.example.test")
    policy = _policy(requested=(rule,))
    verdict = policy.verdict("mcp.example.test")
    assert verdict.org == "requested" and not verdict.ok and verdict.reason == "org_requested"


def test_empty_ceiling_family_is_unknown_and_outside_beats_allowed() -> None:
    rule = AllowedRule("mcp.example.test")
    unknown = _policy(rule, ceiling={"api": ()})
    assert unknown.verdict("mcp.example.test").ceiling == "unknown"
    assert unknown.verdict("mcp.example.test").ok
    outside = _policy(rule, ceiling={"api": ("api.github.com",)})
    verdict = outside.verdict("mcp.example.test")
    assert (verdict.org, verdict.ceiling) == ("allowed", "outside")
    assert not verdict.ok and verdict.reason == "ceiling_outside"
    # another family has no declared ceiling: unknown, so not checked
    assert outside.verdict("mcp.example.test", 443, "workers").ceiling == "unknown"
    wild = _policy(rule, ceiling={"api": ("*.example.test",)})
    assert wild.verdict("mcp.example.test").ceiling == "open"


def test_check_modes() -> None:
    enforce = _policy()
    with pytest.raises(EgressRefusedError) as refused:
        enforce.check("evil.example", 443, "api")
    assert refused.value.reason == "org_absent"
    assert "evil.example" in str(refused.value) and "/admin/egress" in str(refused.value)
    assert _policy(mode="off").check("evil.example").org == "absent"
    assert _policy(mode="warn").check("evil.example").org == "absent"


def test_a_host_open_to_other_families_names_the_family_its_rule_lacks() -> None:
    """#2835: a host allowed for the API but called by the workers was refused as "not allowed", which sent
    the administrator to a rule that already read `allowed`. The refusal names the missing family."""
    policy = _policy(
        AllowedRule("identity.example", (443,), ("api",)),
        AllowedRule("*.example", (443,), ("runners",)),
    )
    with pytest.raises(EgressRefusedError) as refused:
        policy.check("identity.example", 443, "workers")
    assert refused.value.reason == "org_absent", "the verdict is unchanged: the workers may not call it"
    assert refused.value.allowed_for == ("api", "runners")
    message = str(refused.value)
    assert "`identity.example` is allowed in organisation northwind for api, runners but not for workers" in (
        message
    )
    assert "(used_by)" in message and "/admin/egress" in message and "is not allowed" not in message


def test_a_host_open_on_another_port_only_or_to_nobody_is_still_not_allowed() -> None:
    policy = _policy(AllowedRule("identity.example", (8443,), ("api",)))
    for host, port in (("identity.example", 443), ("elsewhere.example", 443)):
        with pytest.raises(EgressRefusedError) as refused:
            policy.check(host, port, "workers")
        assert refused.value.allowed_for == ()
        assert f"`{host}` is not allowed in organisation northwind" in str(refused.value)
    # a request for the calling family keeps its own message
    waiting = _policy(
        AllowedRule("identity.example", (443,), ("api",)),
        requested=(AllowedRule("identity.example", (443,), ("workers",)),),
    )
    with pytest.raises(EgressRefusedError) as requested:
        waiting.check("identity.example", 443, "workers")
    assert requested.value.reason == "org_requested" and "not approved yet" in str(requested.value)


def test_scope_and_fail_closed_without_a_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "enforce")
    assert current_scope() is None
    with pytest.raises(EgressRefusedError) as refused:
        check_current("a.example")
    assert refused.value.reason == "no_policy_in_context"
    with use_policy(_policy(AllowedRule("a.example")), "api", "test"):
        check_current("a.example")
        with pytest.raises(EgressRefusedError):
            check_current("b.example")
    assert current_scope() is None
    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "warn")
    check_current("a.example")


def test_default_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_EGRESS_MODE", raising=False)
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    assert default_mode() == "enforce"
    monkeypatch.setenv("TRANIBOR_FAKES", "1")
    assert default_mode() == "warn"
    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "off")
    assert default_mode() == "off"
    assert default_mode("enforce") == "enforce"


def test_ceiling_from_drops_unknown_families() -> None:
    assert ceiling_from({"api": ["API.GitHub.com", "*.x.test"], "pods": ["a.b"]}) == {
        "api": ("api.github.com", "*.x.test")
    }


def test_only_the_three_mail_ports_open() -> None:
    for address, expected in (
        ("imaps://imap.vendor.example", ("imap.vendor.example", 993)),
        ("imaps://imap.vendor.example:993", ("imap.vendor.example", 993)),
        ("smtps://smtp.vendor.example", ("smtp.vendor.example", 465)),
        ("smtps://smtp.vendor.example:465", ("smtp.vendor.example", 465)),
        ("smtp://smtp.vendor.example:587", ("smtp.vendor.example", 587)),
        ("imaps://xn--bcher-kva.example", ("xn--bcher-kva.example", 993)),
        ("imaps://93.184.216.34", ("93.184.216.34", 993)),
        ("imaps://[2606:4700::1111]:993", ("2606:4700::1111", 993)),
    ):
        assert mail_host_port_of(address) == expected, address


@pytest.mark.parametrize(
    "address",
    [
        "smtp://mail.example",  # no port: 25 by custom
        "smtp://mail.example:25",
        "smtp://mail.example:465",
        "smtps://mail.example:587",
        "smtps://mail.example:25",
        "imaps://mail.example:143",
        "imaps://mail.example:0993",
        "imaps://mail.example:",
        "imap://mail.example",
        "pop3s://mail.example",
        "https://mail.example",
        "mail.example:993",
        "IMAPS://mail.example",
        "imaps://Mail.example",
        "imaps://mail.example.",
        "imaps://mail..example",
        "imaps://bücher.example",
        "imaps://user:s3cr3t-pw@mail.example",
        "imaps://s3cr3t-pw@mail.example",
        "imaps://mail.example/",
        "imaps://mail.example/s3cr3t-pw",
        "imaps://mail.example?password=s3cr3t-pw",
        "imaps://mail.example#s3cr3t-pw",
        " imaps://mail.example",
        "imaps://mail.example\n",
        "imaps://*.example",
        "imaps://",
        "imaps://2130706433",
        "imaps://127.1",
        "imaps://0x7f000001",
        "imaps://010.0.0.1",
        "imaps://[fe80::1%eth0]",
        "imaps://[mail.example]",
        "imaps://::1",
        ["imaps://mail.example"],
        993,
    ],
)
def test_any_other_mail_address_is_refused_with_the_three_forms(address: object) -> None:
    with pytest.raises(ValueError) as refused:
        mail_host_port_of(address)
    said = str(refused.value)
    for form in ("imaps://host[:993]", "smtps://host[:465]", "smtp://host:587"):
        assert form in said
    assert "s3cr3t" not in said, "never the value: it may hold a password"

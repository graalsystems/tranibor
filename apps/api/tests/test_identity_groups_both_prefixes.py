"""ADR 0226 (R7): an identity provider's group is `tranibor:<org>:<group>`, and the former
`choregos:<org>:<group>` is still read for the window. An operator renames the embedded provider's groups
in place (`docs/deployment.md`, "Upgrading past 0.34.4"): what names a group under one spelling keeps
naming whoever carries it under the other."""

from __future__ import annotations

import pytest
from tranibor_api.db.models import AssistantInstallation
from tranibor_api.rbac import Permission, Principal
from tranibor_api.routers.auth import roles_from_groups
from tranibor_api.services.assistant_access import holds, may_manage_groups
from tranibor_api.services.human_groups import groups_for_org
from tranibor_contracts import Role, wire

FORMER = f"{wire.FORMER_NAME}:"
SPELLINGS = [wire.GROUP_PREFIX, FORMER]


@pytest.mark.parametrize("prefix", ["tranibor", "choregos"])
def test_a_namespaced_group_gives_its_role_under_either_prefix(prefix: str) -> None:
    roles = roles_from_groups([f"{prefix}:acme:org-admins", f"{prefix}:other:viewers"], "default")
    assert roles == {"acme": Role.ORG_ADMIN, "other": Role.VIEWER}


def test_the_highest_role_wins_whichever_prefix_names_it() -> None:
    roles = roles_from_groups(["choregos:acme:viewers", "tranibor:acme:org-admins"], "default")
    assert roles == {"acme": Role.ORG_ADMIN}


def test_a_group_with_another_word_before_it_is_bare_and_gives_nothing() -> None:
    assert roles_from_groups(["vendor:acme:org-admins"], "default") == {}


@pytest.mark.parametrize("prefix", ["tranibor", "choregos"])
def test_a_namespaced_group_counts_for_its_organisation_under_both_names(prefix: str) -> None:
    carried = groups_for_org([f"{prefix}:acme:architects", f"{prefix}:other:auditors"], "acme")
    assert "architects" in carried
    # An approval rule written with the new prefix matches the person.
    assert "tranibor:acme:architects" in carried
    assert "auditors" not in carried, "another organisation's group is not this one's"


def test_renaming_a_group_changes_nothing_of_what_its_members_carry() -> None:
    """Before and after the rename, the same set: nobody gains a group, nobody loses one. That covers a
    group of another organisation and a bare one."""
    former = [f"{FORMER}acme:architects", f"{FORMER}other:auditors", "contributors"]
    renamed = [g.replace(FORMER, wire.GROUP_PREFIX) for g in former]
    carried = groups_for_org(former, "acme")
    assert carried == groups_for_org(renamed, "acme")
    assert carried == {
        "architects",
        "contributors",
        *(f"{prefix}acme:architects" for prefix in SPELLINGS),
        *(f"{prefix}other:auditors" for prefix in SPELLINGS),
    }


def _person(*groups: str) -> Principal:
    return Principal(
        user_id="u", email="u@acme.example", org_roles={"acme": Role.VIEWER}, groups=list(groups)
    )


@pytest.mark.parametrize("written", SPELLINGS)
@pytest.mark.parametrize("sent", SPELLINGS)
def test_an_assistant_keeps_its_audience_and_owners_across_the_rename(written: str, sent: str) -> None:
    row = AssistantInstallation(
        audience_groups=[f"{written}acme:desk"], owner_groups=[f"{written}acme:owners"]
    )
    reader, owner = _person(f"{sent}acme:desk"), _person(f"{sent}acme:owners")
    assert holds(reader, Permission.ASSISTANT_USE, "acme", row)
    assert holds(owner, Permission.ASSISTANT_MANAGE, "acme", row)
    assert may_manage_groups(owner, "acme", row.owner_groups)
    assert not holds(reader, Permission.ASSISTANT_MANAGE, "acme", row)
    stranger = _person(f"{sent}other:desk", f"{sent}other:owners", "desk", "owners")
    assert not holds(stranger, Permission.ASSISTANT_USE, "acme", row)
    assert not holds(stranger, Permission.ASSISTANT_MANAGE, "acme", row)

# SPDX-License-Identifier: Apache-2.0
"""The organisation roles an identity provider's groups give.

One reading of the groups, for the sign-in that applies them (`routers.auth`) and for the member's page that
says beforehand what the next sign-in will apply (`services.member_profiles`): were they two, the page could
announce a role the sign-in does not give.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role, wire

from .db.models import Organization, User
from .db.org_aliases import current_slugs
from .edition import group_mapper
from .rbac import rank_of

#: The role groups an identity provider sends, bare or as `tranibor:<org>:<group>` (ADR 0181 C1 named
#: `approvers` and `contributors`; their former names left on 2026-11-23).
GROUP_ROLES: dict[str, Role] = {
    "org-admins": Role.ORG_ADMIN,
    "product-owners": Role.PROJECT_OWNER,
    "approvers": Role.APPROVER,
    "contributors": Role.CONTRIBUTOR,
    "viewers": Role.VIEWER,
}


def roles_from_groups(groups: list[str], default_org: str) -> dict[str, Role]:
    """`tranibor:<org>:<group>` (or the former prefix, which the chart's embedded identity provider still
    sends, `wire.GROUP_PREFIXES`) → role on that org. A bare group only counts for `default_org`.

    When several groups target the same organisation, the highest wins.
    """
    roles: dict[str, Role] = {}
    for group in groups:
        if group.startswith(wire.GROUP_PREFIXES):
            parts = group.split(":", 2)
            org, name = (parts[1], parts[2]) if len(parts) == 3 else ("", "")
        else:
            org, name = default_org, group
        role = GROUP_ROLES.get(name)
        if not org or role is None:
            continue
        if org not in roles or rank_of(role) > rank_of(roles[org]):
            roles[org] = role
    return roles


async def mapped_roles(session: AsyncSession, groups: Sequence[str], default_org: str) -> dict[str, Role]:
    """`{current organisation slug: role}`, by the core's mapper or the one an extension declared (enterprise
    edition: a prefix per organisation, SAML/SCIM groups)."""
    # A group that names a FORMER slug (`tranibor:<old>:<group>`, or `TRANIBOR_OIDC_DEFAULT_ORG` left at
    # the old slug) grants its role on the renamed organisation (ADR 0090). When a current slug and an
    # alias of the same organisation both appear, the higher role wins, as for two groups of one slug.
    roles: dict[str, Role] = {}
    for name, role in group_mapper(roles_from_groups)(list(groups), default_org).items():
        current = (await current_slugs(session, [name]))[name]
        if current not in roles or rank_of(role) > rank_of(roles[current]):
            roles[current] = Role(role)
    return roles


async def role_at_sign_in(
    session: AsyncSession, user: User, organisation: Organization, instance_default_org: str
) -> Role | None:
    """The role the person's next sign-in gives them in `organisation`, if the provider states the groups it
    stated at the last one; `None` when none of them gives one there.

    The subject says which provider signs them in (ADR 0108): a tenant's (`tenant:<org id>:…`) speaks for its
    organisation alone, and a bare group is that organisation's; the instance's bare groups are the default
    organisation's. A development sign-in replaces no role.
    """
    subject = user.oidc_sub or ""
    default_org = instance_default_org
    if subject.startswith("dev|"):
        return None
    if subject.startswith("tenant:"):
        if not subject.startswith(f"tenant:{organisation.id}:"):
            return None
        default_org = organisation.slug
    roles = await mapped_roles(session, [str(g) for g in user.groups or []], default_org)
    return roles.get(organisation.slug)

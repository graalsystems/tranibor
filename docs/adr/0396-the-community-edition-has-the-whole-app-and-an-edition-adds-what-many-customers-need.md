# 0396 — The community edition has the whole app, and an edition adds what many customers need

- **Status**: accepted, 2026-12-30 (stream S112)
- **Concerns**: `startAppRollout`, the gestures `app.install`, `app.rollout` and `project.role.grant`,
  `extensions.declare_app_questions`, the address and the look of an app, the monthly count of installed customers;
  builds on [ADR 0024](0024-two-editions.md), [ADR 0175](0175-an-organisation-may-own-a-host.md) and
  [ADR 0383](0383-an-organisation-s-usage-is-recorded-by-month-and-a-finished-month-is-closed.md)

## Context

ADR 0024 says what the paid axis is: governance at scale, evidence, chargeback and operations over many tenants, never
a security posture that is weaker without it. Apps (ADR 0391 to 0395) are where that line is met for the first time by
people outside the operator: a partner with three customers and a partner with two hundred run the same code, and do not
have the same day.

Two mistakes are possible. Close too much, and nobody tries: a partner who cannot ship an app to a real customer for free
does not become one. Close nothing, and the edition has no reason to exist for the people who would pay for it.

## Decision

1. **The community edition has the whole app.** Screens, partner pages, sign-in, every wall of ADR 0392, the permit of
   a person's decision, the phone, the mailbox, the export, the erasure, the figures of each customer. No limit on the
   number of customers. Nothing that protects a customer is kept for an edition.
2. **It moves one customer at a time.** `startAppRollout` for one installation, forward or back, is free, and so is a
   `dry_run` for all. A pass over several customers needs the feature `app_fleet`, declared by an edition like
   `multi_org`: without it the answer is 409 `edition_feature`, which names the feature and says what works without it. The
   engine is one and in the core: a customer is moved by the same transaction in both editions.
3. **An extension may refuse a gesture, never permit one.** Three gestures join those an extension can check:
   `app.install`, `app.rollout`, and `project.role.grant`, played on **every** way a person gains a role on a project, the
   creation of a project and an invitation accepted included. The target says whether the project is a customer's.
4. **An extension may ask the customer something, in the customer's own app.** `declare_app_questions(list, answer)`: the
   account screen shows what the extension asks this installation's people, in words it gives, with two answers. The
   core carries the question and the answer, checks the session, the installation and the role, writes the audit line,
   and knows nothing of what is asked. Without an extension the list is empty and the screen shows nothing.
5. **An app lives at its organisation's address.** Where a verified host exists (ADR 0175), the links, the manifest, the
   icons and the session of an app use it, and the session's cookie is that host's alone. The theme an extension
   provides is the default look of the organisation's apps. A line on the account screen says what the app runs on; an
   extension that declares `app_attribution` may replace it.
6. **Customers are counted.** The month of ADR 0383 gains `installed_apps`: the installations that were not suspended on
   at least one day. A count, shown to the administrators, that cuts nothing.

## Consequences

- A partner may take the community edition to a hundred customers, with a hundred clicks at each version. That is the
  intended price of not paying, and it is a legitimate choice.
- `app_fleet` is a line of an open-source file. It keeps nobody out who wants to change it, exactly as `multi_org`: what
  an edition sells is what it builds on top, and who answers for it.
- Point 3 makes one door of every way to gain a role: a test walks them, or a check would be a fence with a gap.

## Alternatives

- **Rollouts whole in an edition.** Then the community edition cannot correct an app in use, which is a security
  matter. Refused.
- **A limit on customers.** Easy to sell, and it stops a partner at the moment they succeed. Refused.
- **Everything free.** Honest, and the edition then has nothing for a partner. Refused by the product owner on
  2026-12-28, who asked that the edition be worth it.

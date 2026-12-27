# 0387 — A remote MCP server implements a profile an administrator says it does, and the platform proves it

- **Status**: proposed; story S86-07
- **Concerns**: [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md)
  §2 and §4, [ADR 0378](0378-an-in-house-tool-is-a-project-s-tracker-by-serving-the-tracker-profile-at-its-url.md)
  (the same move for the tracker), [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md),
  [ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md),
  `services/connector_profiles.py`, `PATCH /orgs/{org}/connectors/{name}` (`implements`, contract change)

## Context

Only a plugin's server can implement a profile. A company whose own MCP server already answers a profile's
tools has to deploy a bridge to be reached by an agent that names the profile.

## Decision

1. **The organisation's administrator says it.** `implements` on a connector of type `mcp` declared by URL
   lists installed profiles, several at once. Nothing is inferred from what the server says of itself.
2. **The platform proves it** on the operations the last discovery listed, with the comparison of ADR 0224 §2:
   every tool of each profile listed, the same `access`, the profile's input accepted by the server's, the
   server's `outputSchema` accepted by the profile's (discovery already stores it). A claim that does not
   hold is a 422 with each reason, and writes nothing. One tool of the server may serve two profiles that
   name it, and must then keep both.
3. **Annotations are set aside before comparing** (`default`, `examples`, `deprecated`, `readOnly`,
   `writeOnly`, `$schema`, `$comment`): they refuse no value and server libraries write them. Any other
   keyword outside the profiles' subset (`anyOf`, for one) fails the proof.
4. **A platform argument is an optional property of the server's input** (`action_key`, `work_item_key`), and
   not part of the profile's input. A plugin's server states it in its declaration; a remote server's input
   schema is the only evidence there is.
5. **The floor stands with the claim, proven or not.** While a profile is claimed, a write of the profile is
   not reclassified as a read (by a person or by a later listing), `human_approval` keeps the operation at
   `approval` or closed, and the platform fills the platform arguments. A rule left `allowed` is rewritten to
   `approval`, so that taking the claim back opens nothing by itself.
6. **In Ask, a write stays a proposal.** ADR 0282 leaves rights to the service and takes the person's
   confirmation as the human gesture, `human_approval` included: unchanged here, as for a plugin's server.
   What this ADR guarantees is that a profile write is never offered as a read.
7. **A later listing is judged again**, as is a change to an operation's rule. What the server last listed
   counts, a definition held by a drift included. A claim that no longer holds is kept, not implemented, with
   its reasons on the connector, and audited by the discovery that broke it. A later listing that keeps the
   profile implements it again; drifted operations still wait for a person (ADR 0254).
8. **The declaring plugin.** An upgrade that would break a claim that holds is a 409, as for a plugin's
   server. Uninstalling a plugin whose profile a connector claims is a 409 that names the connector.

## What is proved, and what is not

Proved: the tools are listed, their declared access, and their declared input and output schemas. Not proved:
that the server does what a tool's name says, that a tool it calls a read changes nothing, that it honours the
`action_key` it lists, or that it answers its own `outputSchema` (a read's result that does not is refused at
the call). The proof is of the last listing: a server that changes between two discoveries, or a connector
whose URL was edited and not discovered again, is not seen until the next one. A connector discovered as a
person keeps operations that person's listing did not show (ADR 0288), and those count.

## Alternatives, for the project lead

- **Accept a partial implementation**: a server declares which profile tools it does not support, or lists
  only what its caller may use. Rejected by default: an agent written for a profile would find tools missing
  at run time, as ADR 0224 §2 refuses for plugin servers. A server that only reads implements a profile of
  reads.
- **Infer the claim from the server** (`_meta` on `initialize`): a server would then grant itself an agent.
- **Refuse, for Ask, a write that carries `human_approval`** until an approver group decides it: a change of
  ADR 0282 for every connector, not of this one.
- **Compare `anyOf` with `null`** (what several libraries write for an optional value): a change of the
  comparison, for plugin servers too.

# 0378 — An in-house tool is a project's tracker by serving the tracker profile at its own URL

- **Status**: accepted, 2026-12-24
- **Concerns**: [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (`tracker/plugin`,
  the tracker profile), [ADR 0228](0228-servicenow-is-a-built-in-tracker.md) (a tracker configured per
  project), [ADR 0066](0066-the-organisation-egress-allowlist.md) and
  [ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md) (the
  egress allowlist, the network bounds), `packages/adapters` (`tracker/plugin.py`,
  `tracker/tracker_profile.py`), `apps/api` (`services/tracker_runtime.py`,
  `POST /webhooks/trackers/{project_id}`), the procedure `connector.tracker.tracker-profile`

## Context

A company with a ticketing tool of its own can make it a project's tracker only by writing a plugin: a
server image the platform runs, on Kubernetes, that translates between the tool and the eight tools of the
tracker profile. That server is configured **once per organisation**: its address and its credential are the
organisation's connector's, so two projects cannot follow two different projects of the tool. And the
translation is a second program to write, sign and ship when the tool could answer the profile itself.

The profile (`plugin-tracker-profile.schema.json`) says nothing of a project of the tool: no argument names
one. That is right for a plugin, whose server is bound by its own configuration.

## Decision

1. **A tracker type `tracker-profile`, configured per project like Jira.** The tool serves the eight tools
   over MCP (Streamable HTTP); the connector holds `url`, the MCP address of ONE project of the tool, and the
   sealed `token`, its bearer token. Nothing else: the project of the tool is carried by the address and the
   token, and **the profile does not change**. A tool that serves the profile works for a plugin's author and
   for this connector alike.
2. **Not named `mcp`.** `POST /orgs/{org}/connectors` accepts a type without its kind and finds the kind
   from it. `mcp` is the type of the generic MCP connector; a second kind with that type would turn every
   such call into a 422. The name says what the tool serves.
3. **One adapter.** `ProfileTracker` maps `TrackerAdapter` onto the profile and checks every answer against
   its schema; `PluginTracker` is it with a plugin's names and audit hook. `test()` asks for the eight tools.
4. **The address was typed by a person**, where a plugin server's is written by the platform. Every request
   goes through the organisation's egress allowlist and network bounds, and a redirect is refused: the next
   address is one nobody declared, and it would receive the token. The policy is carried by the client
   (`pin_tracker` loads it when the platform builds the adapter), not read from the caller's context: a
   tracker is called from many places, and one that forgot would be a hole or an outage. The API and the
   workers both call the tool, and a rule names the pods it is opened to, so `test()` also checks that the
   rule covers both. `http` is accepted, as for the generic MCP connector: the allowlist decides on the host
   and the port, whatever the scheme.
   Changing `url` keeps the sealed token, as changing the address of a Jira connector does: whoever may
   write the connector may send its token to another host the allowlist already opens, and to no other.
   Changing the **type** keeps no secret: GitLab's connector also calls its secret `token`, and it would
   have been sent to the tool by the test that follows a save.
5. **The webhook names the project**: `POST /api/v1/webhooks/trackers/{project_id}`. The headers (without
   `Authorization`, cookies) and the body go to the tool's `tracker_parse_event`, which verifies its own
   signature: Tranibor holds no webhook secret. Then what a plugin's delivery gets, by the same code: each
   event de-duplicated on its `delivery_id`, its item re-read, the event dispatched, here to that project
   only. An unknown caller makes the platform call the tool, so the body is capped at 256 KiB before the call
   and the webhooks' rate limit applies. A tool that cannot be asked is a `502`, so that its sender delivers
   again; the cause stays in the logs.
6. **Writes are recorded as Jira's and ServiceNow's are**: the work item's timeline says what was written, by
   which tracker, as the connector's credential. There is no entry of the organisation's audit trail per write;
   a plugin's server has one because it is the organisation's, shared by its projects.
7. **Starting is unchanged.** `agent-ready`, or a start rule of the project; the poll asks the same of each
   key `tracker_list_candidates` answers, so a tool that lists its whole backlog starts nothing by it.
8. **Still no gateway** ([ADR 0105](0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md)). The platform
   calls one tool, for its own bookkeeping, through the generic MCP client as it is: no new client class, no
   route that lists, merges or re-serves the tool, and no agent reaches it by this connector. The doors
   (inbound MCP, A2A, outposts) may not import what builds it, and `tests/licences` checks it.

## Alternatives

- **An optional `project` argument on the eight tools.** Every server of the profile would have to refuse or
  honour it, and a forgotten check would show one project's items to another. An address and a token per
  project are what the tool already checks.
- **An organisation's connector and a project choosing inside it.** One credential would then reach every
  project of the tool, whichever Tranibor project uses it.
- **A generic webhook tracker** (a URL per operation). A second contract for what the profile already says.
- **A webhook secret of ours.** The tool would then have two signatures to hold; the profile already makes
  the server the judge of its deliveries.

## Consequences

- An in-house tool is a tracker on any install, Docker Compose included: nothing to run.
- The tool must answer `tracker_parse_event` for anyone who posts to the public webhook URL: it verifies
  before it reads.
- A label added after an item's creation arrives as `tracker.item.updated`, which starts nothing by its label:
  the poll takes the item on within a minute.
- The new-project wizard saves the connector before the project exists, so the webhook URL, which holds the
  project's id, is read from the connector's procedure once the project is made
  (`GET /procedures/{id}?project=`).

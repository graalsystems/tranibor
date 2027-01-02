# Usage

This page takes a project from nothing to a ticket that an agent carries through to the end.

## 1. Try it without installing anything

```bash
make setup     # uv sync + pnpm install
make demo      # one ticket travels the whole platform, in memory, no cluster
make ci        # lint, strict typing, the test suite, contracts, charts
```

`make demo` uses the `fake` connectors. It proves the machinery, not the integrations.

### Which version is deployed?

**About**, at the bottom of the sidebar (an icon when the sidebar is folded; in the **Menu** under
1280 px), opens a panel with what the deployment runs: the product name, the core's version and
licence, the edition (community or enterprise) and, for an edition that announces them, its
version, publisher and licence, then the build revision and links to the source and the
documentation. *Copy for support* puts the product, versions, edition and revision on the clipboard
as plain text, ready for a support request. The revision reads *not recorded* on an image built
without one.

### Finding anything, and asking (the search box)

The field at the top of every page (**Search or ask…**), **Ctrl+K** (**Cmd+K** on a Mac) or **/** outside a
text field open the search: a large box over the page, which does not move under it. Typing finds, grouped
by kind, the console's pages (and the administration's, for an organisation administrator) and what the
organisation holds that you may open: projects, work items, your artifacts, agents, assistants, workflows,
skills, knowledge bases, connectors and MCP servers, and members for those who read the members list. Each
kind follows the rule of its own list: the search never shows what the list would not (ADR 0266). The match is
on names, keys and titles; a document's content is what **Ask** and the knowledge search answer.

The artifacts found are those of your **Artifacts** page: the ones you kept, by their title, and the ones
shared with you, by the title they were published under, with the name of who shared them. Nobody finds an
artifact that is neither theirs nor shared with them, an administrator included.

**↑** and **↓** move, **Enter** opens the result, **Esc** closes. The first line, *Ask the assistant: "…"*,
opens a new discussion about the page you are on with your words as its first question (**Ctrl+Enter**
from anywhere in the list, **Enter** when nothing is found); the question travels in the request, never in
the address. The search itself sends what you type in the body of its request too, never in the address, so
no proxy or ingress log keeps it. Through the API: `POST /api/v1/orgs/{org}/search` with
`{"q": "invoice", "limit": 5}`.

## 2. Create a project

Three ways, same result: the web wizard (`/projects/new`), the CLI, or the API.

The console's **Projects** page (`/projects`) keeps its three figures (projects, tickets in flight, spent
this month) above the console's table (ADR 0265): project, status, workflow and policy, active tickets,
cost this month against its budget, PRs on first pass, updated and created; it reads every page of `GET /orgs/{org}/projects`, then
searches, sorts and pages, a row opens the project and **New
project** opens the wizard. Ticked projects can be **Suspended** (active ones) or **Archived**, each
after a confirmation, one request per project as the project's danger zone sends it; a refusal is said
per project.

Sign in as yourself with `tranibor login --api-url https://api.example --org acme`: it opens your browser on the
console (over SSH or without a display it prints the link instead) and shows a code; you approve the code in the
console (signed in as you, through your organisation's identity provider), and the
CLI holds a session of yours. It is listed under **My account**, *Sessions* (ending it there signs the CLI out at
its next call), `tranibor logout` ends it from the terminal, and `--fresh` makes the console ask your identity
provider for a new sign-in first. A script or CI keeps using an API token:

```bash
tranibor login --api-url https://api.example --token "$TRANIBOR_TOKEN" --org acme
tranibor projects create billing-api --name "Billing API" --org acme
tranibor projects list
```

`--default-workflow <name>` on `create` makes that workflow the project's default in the same call (API:
`default_workflow` on `POST /orgs/{org}/projects`), instead of a `PUT /projects/{id}/workflow-routing`
afterwards. It must be one the project has once its template is in (`default-request` without a
template); an unknown or inactive name is refused with 422 `unknown or inactive workflow(s): …`, the
routing endpoint's own message, and nothing is created.

`--template <name>@<version>` on `create` also provisions the project: repository, board,
GitOps manifests and scaffolding. Without it, the project is created empty and you attach
its connectors yourself, from the UI (*Settings → connectors*: type and configuration; a secret is typed once and sealed, or given by reference) or the API (`PUT /projects/{id}/connectors/{kind}`).

A project needs, at minimum: a **tracker** (where humans look), a **workflow** and a
**policy**. Everything else has a default or can be added later.

### Connectors

| Kind | Implementations |
| :-- | :-- |
| `tracker` | `github-issues`, `jira`, `gitlab-issues`, `azure-boards`, `internal`, `fake` |
| `scm` | `github`, `gitlab`, `azure-repos`, `fake` |
| `ci` | `tekton`, `gitlab`, `azure-pipelines`, `jenkins`, `github-actions`, `fake` |
| `cd` | `argocd`, `demo`, `fake` |
| `runtime` | `tekton`, `k8s_job`, `aca`, `local_docker`, `agent_sandbox`, `fake` |
| `gateway` | `litellm`, `direct`, `fake` |
| `memory` | `ecphoria`, `lexical`, `fake` |
| `notify` | `slack`, `fake` |

A project only needs what its workflows read ([ADR 0034](adr/0034-connectors-by-capability.md)).
`GET /projects/{id}/requirements` derives it — a guarantee says what it reads (`scope_respected` a
diff; `ci_green` and `scans_ok` the pull request's checks, read through the `scm`, so a CI that reports
its results to the pull request (GitHub Actions, Jenkins with a GitHub plugin) needs no `ci`
connector for the gate; the `ci` connectors `jenkins` and `github-actions` add what the `scm` cannot
do: dispatch a run, follow it to its result and console, rerun failed jobs and receive its events), an agent whose role works in a repository needs an `scm`, a transition that opens or merges a
pull request (`does`) needs an `scm` — and says why for each. An HR project shows
neither `scm`, nor `ci`, nor `cd`; the settings page lists what is required, what is configured,
and *add a connector* for the rest. `GET /connectors/types` reads the adapter registry, extensions
included: each type gives its capabilities, the JSON Schema of its configuration (the console
draws the form from it) and its **secret fields**.

**A connector is tested when it is saved** (S40-05), and again when one of its secrets is set or
cleared or when *Test* is pressed, within 10 seconds (`connector_test_timeout_s`). A failing test
does not refuse the save: the configuration is kept and the card says why it fails. The state reads
**Connected** (with when it was tested), **Failing** (with the error), **Degraded**, **Not tested yet**
(only rows saved before this behaviour) or, for the `demo` and `fake` types, **Demo stand-in**: a
simulation, nothing real is deployed. **Provided by the platform** is claimed only for what a
deployment really provides: `runtime` (its executor), `gateway` and `memory`. Any other required
capability with no connector reads **Not connected**, whatever adapter the factory would build
with an empty configuration. Connectors of the organisation are not tested on save yet.

**Network access.** The platform calls an MCP server, a git repository or a web site from its own
pods, for your organisation, and only for hosts the organisation has opened
([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)). Declaring an `mcp` connector, importing
skills from git or adding a web or git knowledge source checks the hosts first. If one is missing the
console opens a **network access** modal listing each host, whether this organisation allows it
(`allowed` / `requested by X` / `not allowed`) and whether the platform's network does (`declared
open` / `outside the declared ceiling` / `not declared by this deployment`). An administrator
presses *Allow and continue*: the hosts are opened and the connector created in one call. Anyone else
sees who the administrators are and presses *Ask an administrator*; the request waits in the
administrators' inbox and the person retries once it is approved. When the cluster's network also
needs a change, the modal shows it (a snippet to copy, and a prefilled issue when the deployment
configures one): Tranibor cannot apply it. **Administration → Network** has three
tabs. **Hosts** (`/admin/egress`) lists the hosts Tranibor calls: the requests that wait and what the platform must
still open come first, when there are some, and the deployment's mode and ceiling are one folded line below.
**Activity** (`/admin/egress/activity`, `org_admin`) is the network activity; a host refused to an agent because no list
opens it links to opening it, with the agents that asked. A request says the ports and who will call the host before it is
approved, and an approval is refused when somebody widened the request since it was read. A host that the settings
refuse is shown closed, whatever was decided on it. For whoever decides, the list says **what uses each host today**, read from the
connectors and the knowledge sources as they are configured now, not from what asked for it the day it was opened; a
revocation says what stops before it is confirmed. A host opened for a connector or a source and that none names any more
says **No known use**: a connector that moved or was deleted leaves its old host open. Nothing is said of a host opened by
hand, for an import, a remote agent or the agents' runs, whose callers are not all known; a member's own base counts as a
use and is not named. Uninstalling a connector offers, ticked, to revoke the hosts that only it is known to use; the list is
read again once it is gone, so a host something else came to use stays open. A connector whose address changed says on its
page which host it left open. Both are for whoever decides on the hosts.
**Last call** says when the API, a worker or an agent's run last called the host, to a few minutes; a
host nobody called says since when that is counted, because the calls before the upgrade were not recorded. The calls of a
plugin's own server are not in it: it runs apart, under its own network. **Settings** (`/admin/egress/settings`) holds what its agents may reach (the ceiling's
`network` section) and, for an `org_admin`, the outbound proxy: each is a line that says what is set and opens on its
form. The hosts are a searchable, paged list
(OR-1204-16): **Add a host** opens `/admin/egress/new`, where an administrator opens one host or several at once
(anyone else sends a request); a row opens the rule's page, where an allowed host's ports, families and reason
change in place and the host is revoked; ticked hosts are revoked together after a confirmation. A link may fill
the creation page in: `/admin/egress/new?host=api.github.com,uploads.github.com&reason=…&used_by=api&ports=443`
(only `host` is usual; `used_by` defaults to the API, `ports` to 443). The API: `allow_egress` on the add endpoints,
`409 egress_required`, `/orgs/{org}/egress`, `PATCH /orgs/{org}/egress/rules/{id}` (`egress.rule.update`).
The list is one half of the organisation's network policy; the other half is its **bounds**, the
`network` section of its policy ceiling (see *The ceiling's `network` section* below, [ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md)):
a host the ceiling denies, or that lies outside its allowed set, is refused before any opening is
asked for (422 at the add, 403 at the call, in every egress mode), and cannot be opened at all.
The hosts opened for `runners` join every run's network as implied hosts, under the same deny lists.
A connector's hosts are opened for `api` and `workers`: the API calls them for a discovery, a test and
an agent step's tool call (the broker), the workers for a job step's tool call and a governed action's
effect; a run never calls them itself, so never `runners` (#2835). A call refused because the host is
open for other families only says so: ``egress refused: `x.test` is allowed in organisation acme for
api but not for workers (used_by)``, and the fix is that family in the rule's `used_by`, not a new host.

**An outbound proxy for web reading and search** ([ADR 0087](adr/0087-an-organisation-has-one-outbound-proxy.md)).
An `org_admin` can route the organisation's `web_fetch`, `web_search` and knowledge web crawl through one
proxy (typically a rotating-residential provider): `PUT /orgs/{org}/outbound-proxy` with `endpoint`
(`host:port`), `scheme` (`http` or `https`), `username`, `password`, `enabled` and `applies_to` (any of
`web_fetch`, `web_search`, `knowledge_web`, `search_engines`; the last, and a self-hosted Firecrawl's own
fetching, reach the proxy only through the relay below).
The password is sealed ([ADR 0058](adr/0058-connector-secrets-are-write-only-values.md)), write-only
(omit it on a later `PUT` to keep it; 409 when the deployment has no secrets key) and never in an answer or
an audit row. `POST /orgs/{org}/outbound-proxy/test` fetches `https://ipinfo.io/json` through the stored
proxy (even when disabled) and returns the exit IP and country; a failing proxy is a 200 with `ok: false`.

*The relay, for SearXNG and Firecrawl* ([ADR 0091](adr/0091-the-search-engines-reach-the-proxy-through-a-relay.md)).
A self-hosted SearXNG and Firecrawl cannot read the organisation's setting, and the API does not proxy its
calls to an in-cluster Firecrawl. A deployment that wants their traffic through the proxy runs the relay,
`python -m tranibor_api.relay` (the API image, its own Deployment, one per organisation), and points them at it:

- environment: `TRANIBOR_RELAY_ORG` (the organisation's slug), `TRANIBOR_RELAY_API_URL` (e.g.
  `http://tranibor-api:8001/api/v1`, the run's API port, which the chart sets for you: the Service, not a public hostname of the API, where the route the
  relay reads may be refused, see [the run's API and the run door](deployment.md#the-runs-api-and-the-run-door)),
  `TRANIBOR_RELAY_API_TOKEN` (printed by
  `python -m tranibor_api.relay mint --org <slug> --days N`, run where `TRANIBOR_RUN_TOKEN_PRIVATE_KEY` is set;
  it expires, at most 400 days), `TRANIBOR_RELAY_CLIENT_TOKEN` (16 characters or more, shared with the clients),
  `TRANIBOR_RELAY_LISTEN` (`0.0.0.0:3128` by default); it refuses to start without them;
- SearXNG: `outgoing.proxies: {all://: ["http://search_engines:<client token>@<relay>:3128"]}`;
- Firecrawl: `PROXY_SERVER=http://<relay>:3128`, `PROXY_USERNAME=web_search`, `PROXY_PASSWORD=<client token>`;
- network policy: only SearXNG and Firecrawl reach the relay; the relay reaches the API, the proxy's host and
  port, and, for when no proxy applies, the engines' hosts.

The username a client gives picks the kind (`search_engines` or `web_search`); any other username or a wrong
token is a 407. For each connection the relay asks `GET /internal/orgs/{org}/outbound-proxy/{kind}` (answers
reused 30 s): with a proxy, it sends `CONNECT <name>:<port>` to it with the organisation's credentials, and a
proxy that is unreachable, answers 407 or refuses is a 502 naming its endpoint, never a direct connection;
without one, it connects directly, but refuses a name that resolves to a private, loopback or link-local address;
when the API cannot be asked, it is a 502 and nothing is sent. The client's token never leaves the relay.
`DELETE` removes the setting and the password.
- **Fail closed.** A call the proxy cannot carry (unreachable, 407, password lost) is refused with an
  error naming the proxy; it is never sent again directly.
- **The target is still checked** (allowlist, ceiling, private-address refusal) before the proxy sees it.
  `web_fetch` sends `CONNECT <name>:443`, so the proxy resolves the name itself: the platform cannot pin that
  resolution (residual risk, ADR 0087 §4).
- **Reachability.** The proxy host is NOT added to the egress allowlist; the API pods' network policy must
  allow its address and port, or every call fails with the proxy named.
- **Decodo** (and similar): the username carries the options, for example `user-<name>-country-fr` or
  `user-<name>-session-<id>`; use the endpoint and port of the gateway chosen in the provider's dashboard.
- A self-hosted Firecrawl is not routed through the proxy (it is usually in-cluster).

**An MCP gateway** ([ADR 0105](adr/0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md)). An `org_admin`
sets the one gateway the organisation's MCP traffic can go through, from **Connectors → MCP servers**, tab **MCP gateway**
(see *MCP gateway* in the console section below).

**Secrets of a connector are typed once.** Each secret field of a connector (`client_secret` of
SharePoint, `api_token` of Jira…) is a password input: the value is sealed in the database
([ADR 0058](adr/0058-connector-secrets-are-write-only-values.md)) and **never shown again** — the
console shows `set · rotated 3 d ago by x`, with *Replace* (type a new value) and *Clear*. An
operator who prefers a vault can instead give a **reference** (`env:NAME`, or an extension scheme) behind
*use a reference instead*. The API: `secret_values` on create or update, `PUT|DELETE
/orgs/{org}/connectors/{name}/secrets/{field}` (the organisation's administrator) and
`PUT|DELETE /projects/{id}/connectors/{kind}/secrets/{field}` (`connector:write`). If the deployment
holds no secrets key, typing a value answers 409 and says so ([deployment](deployment.md#secrets)).
An org connector can be edited with `PATCH /orgs/{org}/connectors/{name}`.

**Several keys for one field** ([ADR 0089](adr/0089-a-secret-field-holds-several-keys.md)). A type
that pools a field (the market-data providers and their composite, Staan, Brave, Tavily) takes extra keys
in slots `api_key.2` … `api_key.10`, each typed and cleared like a field (`PUT|DELETE
…/secrets/api_key.2`). The adapter uses them in turn: `config.key_rotation` is `failover` (the first
that answers, the default) or `round_robin` (spread the calls). A 429 rests a key for its
`Retry-After` (60 s without one) and the call moves to the next at once; a 401/403 benches it for
10 minutes and the error names its position (`key 2 of 3`), never the value; when every key rests,
the call is a rate limit, never a call without a key. The rest is per process (API, worker). To
replace a key without a gap: type the new one in a free slot, test, clear the old one. Whether a
vendor allows several keys is yours to check: the free market-data sources allow one per person.

**GitHub: no installation id.** A GitHub connector asks for a repository, not for an installation
([ADR 0073](adr/0073-github-app-installations-are-discovered-not-typed.md)). The Tranibor GitHub App is
installed from the console (*Install on GitHub*, which returns to the settings page); the platform
discovers the installation and your organisation claims it. The repository field is a picker over the
repositories the App sees (`GET /orgs/{org}/github/repositories?q=`); an owner the App is not installed
on is refused with `422` and the install link. `GET /orgs/{org}/github` lists the claimed installations
and says how a claim works on this instance; `POST /orgs/{org}/github/refresh` resyncs them from GitHub.
A legacy `installation_id` in a request is ignored. The installation used by a connector and by a run's
git token is always the one the organisation claimed.

In the console, the repository field of a GitHub connector (Settings, Connections) is a searchable list of
the repositories the App can see, each marked private or public. When the organisation has no installation
yet, the field says so and offers *Install on GitHub* (it opens GitHub in the same tab and returns to the
settings page) and *Refresh*. *Type it instead* switches to a text input for a repository the App cannot
list; an owner without an installation is warned about on the spot, with the same install action. A GitHub
card reads "via the Tranibor App on `<account>`", and a save refused with `422` shows *Install on GitHub*
under the error. No screen asks for an installation id.

Until a project can run, its overview opens on a **getting started** list, which is the project's
readiness (below): one list, computed by the API, that the settings page, the CLI and the MCP door share.

A secret is never written in `config` — a secret field there is refused (`422`). A key the
organisation owns is **typed** (`secret_values`, sealed, above). A key the operator keeps in a vault
is named by **reference**, field by field, and resolved when the adapter is built, in the process that
uses it:

```bash
curl -X PUT $API/projects/acme:hr/connectors/tracker -d '{"type": "jira",
  "config": {"base_url": "https://acme.atlassian.net", "email": "bot@acme.test", "project_key": "RH"},
  "secret_refs": {"api_token": "env:CONNECTOR_JIRA_TOKEN"}}'
```

The core reads `env:NAME`; an extension declares other schemes (a vault) with
`tranibor_core.secrets.declare_resolver`. A reference the process cannot resolve fails the
connector test with its name — never a silent fallback to a default value.

`env:NAME` reads only the variables matching `TRANIBOR_SECRET_ENV_PATTERN` (default
`^CONNECTOR_[A-Z0-9_]+$`, chart value `global.secrets.envPattern`); the platform's own variables
(`TRANIBOR_*`, `DATABASE_*`, `PG*`, `AWS_*`, `KUBERNETES_*`, `TEMPORAL_*`) are refused whatever the
pattern. A name outside it is a `422` at write and a connector in error at use. Only a platform
administrator writes a reference (ADR 0088) — on a single-organisation install, that organisation's
administrator; with several, an organisation's administrator and a project owner type the value, and
an organisation connector that holds a reference is reconfigured by a platform administrator only. **Breaking:** a reference written before this rule that is outside the pattern stops
resolving; rename the variable (or widen the pattern) and rewrite the reference.

**Every type has its procedure**, in the app and here. Choosing a type in a form opens a side panel with
what to create at the vendor, which permissions to give, where to paste each value, how to test it and what
the usual failures mean, with this platform's webhook and callback addresses filled in. The same text is in
[`docs/procedures/`](procedures/README.md), generated from the same files
([ADR 0067](adr/0067-a-procedure-per-connector-and-agent-type.md)); `GET /procedures` serves it.

**Installed connectors (the organisation's).** A directory, a device manager, an MCP server is declared once
by the organisation's administrator (*Connectors → Installed*, `POST /orgs/{org}/connectors`),
named, and shared by its projects. It is born with the operations its type declares — a read
`allowed`, a write `approval` (a governed action, [ADR 0035](adr/0035-governed-actions-in-the-core.md)) —
and each operation carries its **policy** (`allowed` *Runs by itself*, `after_person` *Runs once a person
decided on the step before*, `approval` *Waits for an approval*, `forbidden` *Closed*; see below), the **project
groups** it opens to (none: every project) and a price. Only the administrator decides them
(`tools:grant`). A project sees the operations its groups open (`GET /projects/{id}/operations`, paged by the server and filterable by `q` and `connector`, ADR 0206)
and may only **tighten** one: `PUT /projects/{id}/operations/{connector}/{operation}` refuses an
`approval` turned into `allowed` (`422`); `DELETE` returns to the organisation's policy, which a
later hardening by the organisation always overrides.

**`after_person`** (ADR 0391) is read by one thing only: the governed action of a workflow's system transition.
It is born approved when a person's approval or completed task has just moved the work item into the step, once
per decision, with the values and output versions they saw still in place; the action names them. After any
other way in (a timeout, an escalation, an agent or a gate between, a retry, a tracker move, a migration) it
waits for an approval and says "No person decided right before this step". An agent's tool, Ask, an automation
and a planned effect wait for an approval as under `approval`. A decision taken with an API token releases
nothing. Values of the work item that are not in the step's form are not compared.

**An MCP server** is a connector of type `mcp`: its URL, and its key by reference
(`secret_refs: {"token": "env:CONNECTOR_SUPPLIER_KEY"}`); the token is sent as a Bearer by default, or as
`Basic base64(username:token)` with `auth_scheme: basic` and a `username`
([Atlassian's Rovo MCP Server](integrations.md#atlassians-rovo-mcp-server-as-a-connector)). A server that
only takes short-lived OAuth tokens is declared with `auth_scheme: oauth_client_credentials`, a
`token_url`, a `client_id` and a sealed `client_secret`: the platform fetches the token, caches it and
renews it ([the details](integrations.md#an-mcp-server-that-only-accepts-short-lived-oauth-tokens)). It declares no operation — they are
**discovered**: `POST /orgs/{org}/connectors/{name}/discover` (or *discover* in the console) runs
`initialize` and `tools/list` over Streamable HTTP — JSON or SSE answers, the session the server
gives, every page of the list — and returns the diff. A save (declaring it, editing it, setting or clearing a secret) runs the same discovery in
the background once it has committed, so its status reads `ok`, or `error` with the reason, shortly after: a connector
whose server answers a person only reads `needs_person` and one reached through an outpost reads `via_outpost`, as
the platform cannot test them from here. **A new tool is born closed**
(`forbidden`): a server does not add a capability behind the administrator's back. Closed is closed to agents,
workflows and assistants: a connector opened to Ask offers its tools there whatever their policy, with each member's own
rights ([ADR 0282](adr/0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md)), and its page says
so above the tools. A tool whose
input schema **drifts** — `order_laptop` suddenly taking a quantity — is closed again; one the
server stops offering is removed, with what projects tightened of it. A tool annotated
`readOnlyHint` is a read; any other is a write. Only the connector's key reaches the server —
never a person's token, never a run's; a key the process cannot resolve answers `502` naming it,
and the connector shows the error.

**Runs reach these servers through the platform.** An agent's version names the servers it uses
and the tools it takes from each — `mcp_servers: [{"connector": "supplier", "tools": ["track_*"]}]`
(`["*"]` for all; a server named without patterns opens nothing, and the console says so —
"no tool — name tools, or * for all" — on the agent, in its diff and in the builder). A run of that agent sees, as
`supplier__track_order`, the tools that are **in its selection, `allowed`** for its project
(after the project's tightening) and open to its groups — an `approval` operation is a governed
action, not a tool. The agent calls it through `tranibor-tools`; the platform checks the
arguments against the tool's schema (`400`, nothing billed), counts the call against the run's
`tool_calls_per_run` (`429`), calls the server **with the connector's key, resolved in the API**
— the run's pod holds only its run token — records the cost (`provider: mcp:<connector>`,
the operation's price) and a `tool.called` event, and passes what the server returns through the
injection guard: `warn` adds the suspicions to the answer, `block` withholds it (`451`). A tool
outside the selection, `forbidden` or awaiting approval does not exist for the run (`404`).

**A grant may bind the call's arguments** ([ADR 0128](adr/0128-a-tool-grant-may-bind-its-arguments.md)).
Allowing an agent to `sync` every application of an Argo CD is too broad; allowing it on one is not.
A tool in `mcp_servers` is a name or pattern, or `{name, arguments}` where `arguments` is a JSON Schema
(2020-12, no `$ref`, at most 8 KiB) the call must also satisfy:
`{"connector": "argo", "tools": [{"name": "sync_application", "arguments": {"properties": {"name": {"const": "shop"}}, "required": ["name"]}}]}`.
`{project}` stands for the run's project slug (`{"const": "{project}"}`). The same constraint can be written
by the organisation on the operation (`PATCH /orgs/{org}/connectors/{name}/operations/{op}`
`{"arguments": {...}}`, for every agent) and by a project (`PUT /projects/{id}/operations/{connector}/{op}`
`{"policy": "allowed", "arguments": {...}}`): each level only narrows, **all** of them must pass, on top of
the operation's own schema. A call outside one is refused `400` with the problem `arguments_outside_grant`
(`level`: `agent`, `organisation` or `project`; `path`: the JSON path), before an action is proposed or the
server is called; the tool the run is announced carries the narrowed schema. A constraint that is not a
valid schema, uses `$ref`, names an argument the operation does not have, or is on a pattern that matches
no operation of an organisation connector is refused (`422`) when it is written. Not covered: catalogue,
extension and web tools, and an application addressed by another argument than the one constrained.

**A call's arguments can ask a person** ([ADR 0250](adr/0250-an-operation-s-approval-may-depend-on-its-arguments.md)). An operation that is
`allowed` may still need a person for some calls: a payment above 1 000, a deployment to `prod`. Each level
writes an `approval_when`, a JSON Schema over the call's arguments with the rules of `arguments` above: the
plugin's server on the operation (`approval_when` in `servers/*.yaml`, refused at load when it names an
argument the `input_schema` does not declare or sits beside `human_approval`), the organisation
(`PATCH …/operations/{op}` `{"approval_when": {...}}`), the project (`PUT /projects/{id}/operations/{connector}/{op}`)
and the agent's grant (`{"name": "pay", "approval_when": {"properties": {"amount": {"minimum": 1000}}}}`). A call
that satisfies **any** of them is proposed as a governed action instead of being made, whatever the policy says,
and the action's `approval.reason` names the level and the JSON path that matched. A condition only adds a
person: it never frees a call that is `approval` or `forbidden`, and writing one on such an operation is refused
(`422`). A condition the platform cannot evaluate asks a person, and a property the call omits satisfies
`properties`, so `{"properties": {"env": {"const": "prod"}}}` also asks for a call with no `env`: write what is
free as `{"not": ...}` with `required` to fail toward a person. The tool the run is announced says that some of
its calls ask a person and is never `readOnlyHint`. A chat session has no one to ask: a matching call is refused
`403` with `approval_required`. In the console, an operation with the organisation's condition is marked
*conditional approval* in *Connectors → Installed*; its settings say the condition in words ("amount is at least
1000"), with the stored schema folded below, and, on an `allowed` operation, a form writes or clears it: one
row per rule (an argument, a test, a value), any or all of which must hold. Every test but *is given* also holds
for a call that leaves the argument out. A condition the form does not write itself, to the last keyword, is
shown and edited as the JSON Schema it is, which *Write it as a JSON Schema* also opens (S56-07). A project's *Guardrails* show the organisation's and the project's condition
per operation, and write the project's on an operation the project leaves `allowed`: the rule is put again with
its policy and its constraint, and cleared on a rule that holds nothing else, the rule goes. The API refuses
what it cannot read and says why. The access view (`/access`) shows each level's condition beside the tool;
the console does not show or write an agent grant's.

**The catalogues, and who may do what** ([ADR 0074](adr/0074-catalogue-rights.md)). Two read-only
catalogues list what the platform offers (*Connectors → MCP servers* and *Connectors → Connector types* in the console; installing from either lands in *Connectors → Installed*): `GET /orgs/{org}/mcp-catalogue` and `GET /orgs/{org}/connector-catalogue`
(the registry's connector types by family, organisation or project scope, where each is installed or
configured; platform plumbing and fakes are left out). **Every member of the organisation reads them**,
whether the role is an organisation role or only a project role. Each entry carries `can`
(`install`, `configure_projects`, `enable_projects`) and `cannot_reason`, decided by the server:

| Gesture | Organisation admin | Project owner | Other member |
| :-- | :-- | :-- | :-- |
| see | yes | yes | yes |
| install an organisation connector (MCP server, directory, documents, network operations) | yes | no | no |
| configure a project connector (tracker, scm, ci, cd, notify) | yes | in their project | no |
| set availability, operation policies and groups | yes | no | no |
| configure one connector (settings, secrets, description, discovery) | yes | no | a member of its manager groups |
| enable or disable an organisation connector for a project | any project | their project | no |

**Who manages and who uses one connector** ([ADR 0279](adr/0279-a-connector-is-managed-and-used-by-the-groups-the-organisation-names.md)).
`PATCH /orgs/{org}/connectors/{name}` `{"manager_groups": ["infrastructure-admins"], "user_groups":
["infrastructure-admins"]}` (administrator only; slugs of the organisation's groups, [ADR 0160](adr/0160-groups-belong-to-the-organisation.md),
or of the identity provider's; the console's *Access* fact on the connector's page does the same). A member of a
manager group configures that connector (its settings, secrets, description and discovery) and nothing that
decides who reaches it: availability, both lists, `allow_egress`, deleting it, its operations' policies and a
key the deployment holds stay the administrator's. A non-empty `user_groups` offers the connector's tools only
to a run acting for a member of one of those groups (the accepted responsible person, else the initiator) and
to a member's discussions, Ask's included when the connector is opened to it; a run with nobody behind it is
not offered them, and its reach report says `restricted to the groups …`. Empty lists are as before: the
administrator configures, everyone uses. Each change of a list is audited as `org.connector.groups`.

An organisation connector is `all_projects` (the default through the API: every project whose groups
match reaches it) or `selected_projects`: only the projects it is enabled for. Set it with
`PATCH /orgs/{org}/connectors/{name}` (`{"availability": "selected_projects"}`, administrator only;
the install and declare bodies take it too). Switching to `selected_projects` turns it on for no
project. An owner or an administrator then enables it per project:
`PUT /projects/{id}/org-connectors/{name}/enablement`, `DELETE` to turn it off (`409` while the
connector is available to every project), `GET /projects/{id}/org-connectors` to see the state. A run
reaches the connector only if it is enabled for its project, the effective policy is not forbidden, the
groups match and the agent version selects it; the same holds for governed actions. An assistant's
discussions and task steps are the exception: a need the administrator bound to the connector while it was
`selected_projects` reaches it from the person's personal space without an enablement there (ADR 0133
amendment), under the same policy, groups and identity. A binding made before the connector was restricted,
or before S63-89 recorded the lift, lifts nothing, and the installation's readiness says so
(`need_unreachable`) until the administrator binds it again ("Give `X` to the assistant" on the installation
page). A member's space is never enabled one by one (`409`): `PATCH /orgs/{org}/connectors/{name}` with
`{"available_in_spaces": true}` (administrator only, audited as `org.connector.spaces`) makes a
`selected_projects` connector reach every member's space, and the connector's answer carries the flag (true for
an `all_projects` connector, which reaches the spaces as before; ADR 0348 point 6).

The organisation's administrator also sets the policy of the members' spaces: `GET` and
`PUT /orgs/{org}/space-policy` (`SpacePolicy`, audited as `space_policy.update`). Its network allow and deny
lists, memory and personal runner switches are copied into every space's own policy when it is set and into a
space when it is created; a host outside the organisation's ceiling is refused (`422`, `outside_ceiling`). Its
`month_cap_usd` bounds what one person spends in their space in a calendar month, whichever installation,
task, discussion or automation spends it: a turn is refused (`409`, `budget_exhausted`, rung `space_month`), a
task run is refused (`409`), and a stage reserves no more than what is left. `run_cap_usd` bounds one run of a
work item in the space, `audience_groups` (`@members` by default) says who may spend in their space at all
(`409`, `space_spend_refused`, otherwise), and `lent_subscription_allowed` false lends no subscription there.
`search_query_reuse_allowed` (false by default) says whether a space's web search may go through an engine that
reuses queries, or does not say whether it does: a space runs the default policy, which refuses such an engine
and which nobody edits, so this is where the organisation accepts it for its members' spaces, discussions with
an assistant included. It is read when a search is judged, never copied into a space's policy, and it is
never wider than the ceiling: without the ceiling's `allow_query_reuse` it changes nothing. A team project is
not read through it: its own policy decides. The member is told: `GET /orgs/{org}/me/space` answers
`policy.search_may_reuse_queries`, true when the setting is on and the ceiling accepts reuse too, and the
overview of their space then says so in one sentence.

What the administrator sees of the spaces is counts and totals, never content, and no one else's spend by name
(ADR 0348 point 7, ADR 0344 §9). `GET /orgs/{org}/spaces` (administrator only, `403` otherwise) lists one row
per member's space, ordered by e-mail then id, one page at a time: its owner, its state (`active`, or `frozen`
once its owner left the organisation), its cap, how many of its owner's schedules, task subscriptions and event
rules are on, and when it was last used; `month_spent_usd` is given on the reader's own row only, and is null on
every other. `q` matches a substring of the e-mail or the name, `state` keeps one state. The same rule holds on a
member's page: what the person spent this month is all of it to them, and to an administrator their team
projects' spend only.

**Personal use in the organisation's cost report** (`GET /orgs/{org}/costs`, its CSV, and every filter) is every
line booked in a member's space, a discussion about a team project included (that project shows an amount and a
count, never who), and what an erased space left. To its own person it is named; to everyone else:

| grouped by | others' personal use |
|---|---|
| `person` | one row, `Personal use` |
| `project`, `work_item`, `run`, `code_session` | one row, `Spaces` |
| `agent`, `workflow`, `assistant` | under a name only when five or more other people are behind it, else in `Personal use` |
| `day`, `stage`, `model`, `backend`, `size`, `kind`, `origin` | with the report's other lines |

Filtered by `agent`, `workflow`, `work_item` or `assistant`, the report leaves others' personal use out
altogether unless five or more of them are behind what the filters keep, so its total is then the teams' and the
reader's own. Unfiltered, or filtered by `kind` and dates only, the total holds everything. A total is not a
secret: where one person alone has used their space in a period, `Personal use` is theirs, and two filtered
reports that each hold five people can still be subtracted from one another. The Prometheus cost, daily cost and
denial gauges sum every space under the label `personal`.

In the console, **Connectors → MCP servers** (`/connectors/mcp-servers`; `/library/mcp-servers`, `/catalogue/mcp-servers` and the former administration path redirect) shows each entry's Install button disabled, with the server's reason, for anyone who may not install. The install panel asks whether the server is available to *selected projects* (the default) or *every project*; an installed server says where it is on ("on in billing-api", "on in no project yet"; past three projects "on in a, b and 6 more") and **Projects…** opens a panel that turns it on or off per project — sorted, with how many are on, and a filter from six projects on; an entry installed twice names each installation on its button ("Projects of github-eu…"). Every organisation page that names projects follows the same rule (ADR 0240): three names at most on a card, a row or a badge, the full list in a panel, on the entry's page or in its title. **Connectors → Connector types** (`/connectors/types`) lists every connector type of the registry by family (source code, work trackers, CI, deployment, documents, directory, network operations, notifications), each with its icon, whether it is an organisation or a project connector, where it is installed or configured, and what the caller may do as the server decided: *Declare* (administrator, lands on the declare form with the type chosen), *Configure…* (the project's owner: a panel lists the projects where the type is configured and those where the caller may configure it, each linking to the project's *Settings › Connections*; a single project is linked directly as *Configure in <project>*, and `?project=<slug>` — the link from a project's Connections — puts that project first with *Other projects…* for the rest), *Projects…* (turn an installed connector on per project), or the server's reason. A card never grows with the number of projects: it names three at most ("on in a, b and 6 more"). *List* (`?view=list`) shows the same entries and actions as a table. *Administration → Connectors* sets each connector's availability, after a confirmation that every project loses it until it is enabled.

**Library → Plugins** (`/library/plugins`, S43-08, OR-1209-plugins) is the console's table (ADR 0265) with a row per plugin of the organisation: the ones installed, the ones the deployment's sources offer and the ones with an install waiting for a second administrator. Columns: plugin and description, status (installed or not, the newer version available, *Waiting for approval*, *Default*), installed version, version offered (per source when several offer it), source, publisher and licence, what it brought by kind, installed when and by whom. It is searched (name, description, source, publisher, licence, content, version), sorted (rows that need someone come first), paged, and filtered by status (*All*, *Installed*, *Updates*, *Waiting for approval*, *Not installed*) and by source; both filters are in the address (`?status=updates&source=<source>`), so they can be linked. *Check for updates* reads the sources now. Ticked rows are *Installed* (at the version the one source offering an admissible version gives), *Upgraded* (to the newer version) or *Uninstalled*, each after one confirmation, one request each, with each refusal named; a request answered 202 is not counted as done: the outcome names each plugin that waits for a second administrator and why. There is no Create button (a plugin is published to a source) and no bulk approval (the second administrator reads each request's reason and digest). Below the table, **Sources** lists the deployment's plugin sources as a second table (index, trust: keyless identity and issuer, key fingerprint, or the offline directory; the plugins offered; read, or the reason the index could not be read); a row opens the table filtered on that source, and a source that did not answer says that its plugins are missing from the list. Each row opens the plugin's own page, `/library/plugins/<plugin>`, installed or not: the requests waiting for a second administrator with their reasons (*Approve and install*; the administrator who asked sees the API's refusal if they approve it themselves), what is installed (short content digest, what it brought, its profiles, servers and instances, the newer version → *Upgrade*, *Uninstall* after a confirmation, then what was removed and what was kept as the organisation's own), and each source's versions with the version to install (one outside this core's range is struck through and not offered). A plugin named `installed` or `profile` opens at `/library/plugins/installed?name=<plugin>`, which is also the address the page had before. An install or upgrade answered 202 says *Waiting for a second administrator* and why. Each server of a plugin shows its connector's state (`unconfigured` until its settings satisfy the server's schema, then `deployed`) and *Configure* opens the connector's own page on its settings (`/connectors/installed/<server>?settings=open`) with the server's own settings and secret fields; a server that is `unconfigured` lists there, field by field, what it still needs (a **Configuration needed** panel: the settings to fill, then the secrets, which are sealed and never typed in the settings form). Members read everything; the gestures are disabled for them with the reason ([plugins](plugins.md)).

**The MCP catalogue** ([ADR 0065](adr/0065-catalogues-of-mcp-servers-and-skills.md)) is a list
of well-known MCP servers shipped in the image, so an administrator does not need to know a
vendor's URL by heart: `tranibor_core/mcp_catalogue/catalogue.yaml`, about two hundred entries
refreshed every week through a reviewed pull request, validated by a JSON Schema. **An entry is an offer, not a connector**: nothing is installed, no
tool is open, no network call is made by listing it. Each entry says who publishes it, whether it is
*official* (the registry namespace, the repository owner or the host belongs to the vendor, decided
from a reviewed vendor map and never set by hand), its licence, its stars with their date, how it
authenticates (`none`, `bearer`, `header:<Name>` or `oauth`) and the host the API must be able to
reach (`egress_hosts`). What a release can do with an entry is computed, not stored:
`installable` (a hosted Streamable HTTP server with a static key or none), `needs_oauth` (listed, not
installable until a connector can carry a per-user authorisation) and `needs_hosting` (a server
that runs as a local process: running a third party's code is the operator's decision, so it is
listed with what to run and nothing more).

A search provider's entry (`perplexity`, `tavily`, `brave-search`, `kagi`, `exa`) carries `data_handling`: what the
provider keeps of the queries (`query_retention_days`, `query_reuse`, `region`, `terms_ref`; `null` is unknown). Their
terms were not reviewed, so each field is unknown. When the organisation's policy ceiling has a `web_search` section,
an install is refused 422 `data_handling_exceeds_ceiling` (with the `reasons`) if the entry's declaration fails the
section's `max_query_retention_days`, `allow_query_reuse` (false unless set) or `regions`: an unknown value fails every
bound that reads it, as it does for the built-in `web_search` ([ADR 0324](adr/0324-a-search-provider-in-the-mcp-catalogue-declares-what-it-keeps-and-the-ceiling-bounds-its-install.md)).
Without a `web_search` section nothing is bound.

**Installing an entry** is `POST /orgs/{org}/mcp-catalogue/{entry_id}/install` (the organisation's
administrator only; *Connectors → MCP servers* in the console: search, category, *official only*, *installable only*; an install opens a panel for the name and the secret reference, then discovers the tools and lands on the connector). It declares an
ordinary `mcp` connector through the same door as `POST /orgs/{org}/connectors`: `{"name": "notion",
"secret_refs": {"token": "env:CONNECTOR_NOTION"}}` (the name defaults to the entry id; the
credential is a reference, never a value, and an entry that needs none refuses one). The connector
remembers `catalogue_entry: "<id>@<catalogue_version>"`, so the catalogue shows which entries are
installed and which have an update; it has **no operation** until *discover* runs, and each tool is
born closed as for any MCP connector. An entry that is `needs_oauth` or `needs_hosting` answers
`422` with the reason. `GET /orgs/{org}/mcp-catalogue` filters on `q`, `category`, `install` and
`official`, and says per entry whether the deployment declares its host reachable from the API
(`egress`, see [deployment](deployment.md#the-mcp-server-catalogue-egress-and-your-own-entries)). A
server that wants its key in another header than `Authorization` (`X-API-Key`) takes `auth_header` in
the connector's configuration.

**An entry may ask for the address of your own server** (finding #953): a server each organisation runs or
rents itself has no fixed `remote` but a `remote_template` (`{base_url}/mcp`) and `required_settings`, each
a `url` (the base address: https, a host, no credentials, query or fragment) or a `string` (one host label
or path segment), with its title and description. The console's install panel asks each one and shows the
address they form; the API takes them as `settings` (`{"settings": {"base_url": "https://crawl.acme.example"}}`),
forms the address, keeps the values in the connector's `catalogue_settings` and checks the formed host
like any connector's: the platform's network policy, then the organisation's egress allowlist
(`409 egress_required`, or opened with `allow_egress`). A missing setting is a `422` whose `code` is
`mcp_setting_required`; a malformed or unknown one, or an address on one of the entry's `refused_domains`
(a vendor's cloud the platform refuses), is a `422` `mcp_setting_invalid`; both name it in `setting`.
Through the MCP gateway the address is the gateway's, and settings are refused. A setting only ever goes
into the address: the platform runs no catalogue server's process, so it has no environment variable or
command-line argument to give one ([ADR 0065](adr/0065-catalogues-of-mcp-servers-and-skills.md), amendment
of 2026-12-17). Firecrawl's MCP server stays out of the catalogue: it is a process the platform does not
run, and it reaches Firecrawl's cloud unless that process is configured otherwise, which the platform
cannot see ([ADR 0086](adr/0086-firecrawl-is-self-hosted-only.md)).

The file is **generated, not typed**: `make catalogues` replays recorded answers of the official
MCP Registry and of GitHub over the reviewed seed in `tools/catalogues/mcp/seed.yaml`, drops
what the rules refuse (archived, deleted, tunnel or relay hosts, anonymous hosting, aggregators,
arbitrary command execution, a hosted process without an open licence) and writes the same bytes
every time; `make catalogues-check` fails when the committed file differs. To propose a server, add
a line to the seed and run `make catalogues-record` (network and `GITHUB_TOKEN`), then review the
diff — see the [runbook](runbooks/refresh-catalogues.md).

**A directory: `entra`** (Microsoft Entra ID through Graph, kind `identity`) is declared like any
connector of the organisation — tenant, application, the **administrative unit** the platform may
touch, and the application secret by reference. Its six operations come with their input schema:
`get_user` (a read, `allowed`), `create_user`, `add_to_group`, `remove_from_group`,
`disable_user`, `revoke_sessions` (writes, `approval`). Each is **idempotent**, because a governed
action replays: an account is looked up by UPN before it is created, "already a member" is a
success, removing a missing member too. An account the platform creates enters the administrative
unit; a gesture on an account outside it is refused, named, before anything is written. Graph's
`Retry-After` is honoured. With `TRANIBOR_FAKES=1`, a scriptable Graph answers instead.

**Business families: `mdm`, `shipping`, `access_control`.** A device manager (enrol a device for
its user, wipe it when it comes back, read it), a carrier (ship a parcel, book a collection — one
per reference —, track it) and badge readers (activate a badge for its holder, deactivate it, read
it) are declared like a directory, with `kind` and the key by reference (`api_key`). Reads are
`allowed`, writes `approval`. Every write is **idempotent**, and one that contradicts the state is
refused, named: a device enrolled for someone else, a reference already taken by another parcel, a
badge the readers do not know — a mistyped UID would leave the real badge opening doors. These
families have **no real type yet**: type `demo` keeps them in memory, each process its own — a
demonstration, refused in staging and prod: there the console does not offer it, and declaring one
is a 422. Where the API and the orchestrator are several
processes, give the `demo` connector a `url`: it then reaches the fakes served by **one** pod
(`demoFakes.enabled` in the chart, `python -m tranibor_adapters.fakes.server`), which also serves a
fake Microsoft Graph for an `entra` connector whose `graph_url` and `login_url` point to it, and a
demonstration environment for a `cd: demo` connector (`/cd/mcp`): the provisioning steps of a demo
project write and wait there, with no Argo CD — refused in staging and prod too. A supplier's agent needs no family: it is an MCP
server like any other, its tools discovered and born closed.

**Market data: `marketdata`.** A connector family of the `investment-research` plugin's extension,
`tranibor-investment-research` ([ADR 0181](adr/0181-the-contracts-speak-no-trade.md), O4-4), not of the
core: the published API and worker images install it, and its setup procedures come with the plugin's
content ([Plugins, extensions and editions](site/build/plugins-and-trades.md)). Daily prices for stocks
and ETFs, read **through the platform**: the run's sandbox keeps its egress closed, provider keys stay on the API side (`secret_refs`, never in
the pod), and every call is a row of the cost ledger. Read-only, so both operations are `allowed`:
`get_bars` (`symbol`, `start`, `end` as `YYYY-MM-DD` — bars sorted, one per date, `adj_close` null
when the source has none) and `get_instrument` (`symbol` — name, `stock`/`etf`/`unknown`, currency,
exchange). A run sees them as `<connector>__get_bars` and `<connector>__get_instrument`. A symbol
must match `^[A-Za-z0-9.^=_-]{1,20}$` and can never change the URL; an unknown symbol or a quota
is a named error (`422`).

| Type | Source | Config | Secret | Mind |
| --- | --- | --- | --- | --- |
| `stooq` | daily CSV | `suffix_map` (ticker suffix to Stooq market: `""` is `.us`, `.L` is `.uk`, `.DE`, `.HK`, `.T`, `.WA`, `.PA` are mapped) | `api_key` (optional, appended as `&apikey=` when Stooq asks for it) | not dividend-adjusted; only `.us` is a known quantity, the other markets are unverified, hence the map; on 2026-10-14 Stooq answered scripts with a JavaScript browser check, reported as a source failure |
| `yahoo` | unofficial chart endpoint | — | — | **personal use only, may break** without notice; has `adj_close` |
| `alphavantage` | `TIME_SERIES_DAILY` | — | `api_key` | free tier about 25 requests a day, unadjusted, recent history only |
| `composite` | the three above | `sources` (types, in order), `source_configs`, `cross_check` (default true), `tolerance` (default 0.02) | `stooq_api_key`, `alphavantage_api_key` | falls back on an error or an empty answer; with `cross_check` the next source that answers is compared on common closes: `cross_check: {source, common_days, max_rel_diff, diverging_days}` — it reports a divergence, it does not pick a winner |

The composite lists provider **types**, not other connectors (an adapter is built from one
connector's configuration and secrets), hence the flat `<type>_api_key` secret fields. With
`TRANIBOR_FAKES=1` a `fake` serves deterministic synthetic bars (a random walk seeded by the symbol,
business days only): the extension registers it as the family's `fake` type, as the core does for its
own, and tests script it as `tranibor_investment_research.marketdata.fake.FAKE`. Every tool call also records `request_sha256` and `response_sha256` (SHA-256 of
the canonical JSON) in its `tool.called` event, so a result can later be matched to what the run was
served, and, for a call that left for an MCP connector, `trace_id`: the W3C trace id of the run, sent to the
connector in the `traceparent` header of the call (agent and job steps alike; a write an action plays also sends
its `Idempotency-Key`), so the call can be found in the connector's own logs; and `response_bytes`, the size in UTF-8 bytes of that same canonical JSON of the result: what
the call put back into the model's context (S57-01). It also records `origin`, the door the call came through —
`model` (the agent's MCP client), `script` (a script, through the runner's tool bridge), `job` (a job
step) or `recipe` (a recipe's script in a `make` job, ADR 0334 §2: read from the run, never from a header,
with the SHA-256 of the work item's script as `script_sha256`) — from the call's `X-Tranibor-Tool-Origin` header (absent: `model`; any other value is a `400`
problem), and `script_sha256` when an `X-Tranibor-Script` header names the script (64 lowercase
hexadecimal characters, else `400`). A job step's calls are `job` whatever they send: the API reads it
from the run (`backend: job` and the job's spec, both written by the orchestrator), not from the
header, and keeps no script digest for them (a job has no tool bridge to journal a script); a run that
is not a job step sending `job` is a `400` problem (`tool_origin_refused`), because the API knows the
claim false (S57-06). The same `origin` and `script_sha256` are written on the call's cost ledger line
and on its `execute_tool` span (`choregos.tool.origin`, `choregos.tool.script_sha256`). They are
attribution: no authorisation reads them, and every refusal of the route (unknown tool, cap, catalogue
write, arguments, a proposal for a write under approval) is the same for every door (ADR 0122 §2, §4).

`memory: lexical` keeps the project's memory in Tranibor's own database — no extra service,
and a lexical, not semantic, search: there is no `vector` extension behind it. It was called
`pgvector` until 2026-09-26, which promised something the code does not do; that name still
works as a deprecated alias. A project and an organisation that declare no memory get the deployment's:
Ecphoria when the deployment sets `TRANIBOR_MEMORY_URL` (the chart always does), the lexical memory
otherwise (the personal bundle, which runs no Ecphoria). The console's platform default says the same.
a lexical ranking instead of embeddings, the same governed writes. The connector type decides
for both the API and the orchestrator; on PostgreSQL the memory is read under the project's
organization, like everything else under row-level security.

A project's `memory` connector works in the project's own tenant: it does not set `tenant` (refused when saved; an
organisation's connector may name the tenant of its global memories). The deployment's credential goes to the
deployment's address only: a `memory` or `gateway` connector with its own `base_url` brings its own secret, or is built
with none ([TRANIBOR-9](adr/TRANIBOR-9-a-project-connector-does-not-set-the-deployments-tenant-or-credential.md)).

`gateway: direct` lets agents use credentials they bring themselves. It is the honest choice
for a bench, and it says what it costs: **no spend is measured and no cap applies** — only
the turn and minute budgets still hold.

### Project settings and readiness

`GET /projects/{id}/readiness` (`tranibor projects readiness <slug>`, exit code 1 while something is
to do) says what a project still lacks to run. It is computed from stored state only: the last connector
tests, the policy, the members, the workflows. It makes no network call (but one: the object store, when a workflow writes files, see `object-store`), so a read is fast, and it does not
prove live connectivity: *Test now* (the connector test endpoint) refreshes what it reads.

Each item has a `state` (`done`; `check`: it works but deserves a look; `todo`: the project cannot run as
intended; `not_needed`: the workflows do not need it), a one-sentence `detail`, a `section` (`general`,
`connections`, `agents`, `guardrails`, `people`, `notifications`, `tools`) and a `fix`: a console link and who
can do it (`project_owner`, `org_admin`, `platform_operator`, or `external` for the identity provider or a
vendor). `ready` is true when no item is `todo`.

| Item | `todo` when | `check` when |
| :-- | :-- | :-- |
| `provisioned` | the project is not active (the failing provisioning step is named) | |
| `workflow` | no active workflow | none is the default |
| `workflow-template` | never: a project keeps running its version | an active workflow still marked `source: template` differs from the one the project's template ships on this image (compared on the parsed definition: a comment or a reformatting is not a difference). The detail names the workflow, its version, both checksums and the template file; the fix is to publish that file as the next version (`tranibor workflow push`, or `PUT /projects/{id}/workflows/{name}` with `source: template`). A work item in progress stays on its version. Not listed without a template, for a workflow published by hand (`platform`, `repo`), or when the template no longer ships it or comes from the database |
| `connector-<capability>` | a workflow needs it, none is configured and the deployment does not provide it, or its last test failed | a `demo`/`fake` stand-in, or never tested |
| `connector-<kind>-secrets` | a secret field of the type is not set (webhook secrets excepted) | |
| `connector-<kind>-stale` | | the last passing test is older than 7 days |
| `github-app-<kind>` | the repository's owner has no installation claimed by the organisation ([ADR 0073](adr/0073-github-app-installations-are-discovered-not-typed.md)); `not_needed` without an App | |
| `runtime-class` | the policy says `sandbox.runtime: gvisor` (or `kata`) and the deployment cannot give it: the `agent_sandbox` warm pool runs another RuntimeClass, or, under any executor, `global.runner.runtimeClass` is not a class of that family (`kata-vm-isolation` or `runc` for `gvisor`): every run would be refused at start. Done, naming the class, when `k8s_job` or `tekton` runs it. Not listed for another executor, under fakes, when the policy asks for none, or when the deployment never set `global.runner.runtimeClass` (its class is then unknown); under `k8s_job` and `tekton` neither when it is set empty (the pod names `gvisor` or `kata` itself, which only the cluster can judge) | |
| `agent-isolation` | the deployment runs every agent in a container of its own (`global.runner.agentIsolation: container`, [ADR 0146](adr/0146-the-runner-and-the-agent-do-not-share-a-container.md)) and the project's executor does not declare `separate_agent`: every run would be refused at start, with the same sentence. Under `process` it is listed only in `staging` and `prod` ([ADR 0222](adr/0222-an-agent-does-not-ship-unisolated-in-production-without-a-named-opt-out.md)): `todo` when every run would be refused, `check` when the operator named `TRANIBOR_AGENT_ISOLATION=none-accepted`. Not listed otherwise, nor under fakes | |
| `repository` | a repository is needed and has no URL | |
| `repository-checks` | | no `delivery.repo.test_command` and no `dod.facts`: the runner measures nothing |
| `backend` | the default backend is not enabled on the deployment | |
| `models` | a `profile:` named by an active workflow is defined nowhere | the pairing with the default backend has no eval (unless `allow_unvalidated`) |
| `budgets` | | `budgets.ticket_usd` or `budgets.daily_project_usd` unset |
| `people-owner` | nobody is `project_owner` | |
| `people-tech-lead` | nobody may be the tech lead (no `project_owner`, no `org_admin`) | the person `responsibility.tech_lead` names is no longer an owner nor an administrator: the next one answers. Says who it is, and why ([ADR 0403](adr/0403-an-open-work-item-always-has-a-responsible-person.md)) |
| `people-unheld` | | an open work item nobody holds: given within ten minutes, unless none of the people who may hold it reads a restricted base it names. Not listed at zero |
| `people-group-<group>` | | a human actor's group was never carried by anyone at sign-in |
| `notifications` | | findings or memory reviews announce and nothing is set, or the connector was never tested |
| `object-store` | an active workflow declares a file output (`output_types` other than `markdown`/`json`) and a `HEAD` on the store's bucket fails: unreachable, credentials refused, bucket missing, no access key set. The probe writes nothing, waits 5 s at most and is cached for a minute. Not listed when no workflow writes a file. Not part of `/readyz`: an unreachable store does not take the API out of service | |
| `tools` | never: informational | |
| `first-item` | | nothing filed yet |

A capability that the deployment provides when a project configures none (the executor, the gateway, the
memory service, the internal tracker) is `done` ("provided by the platform").

## 3. Write the workflow

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: default-simple, version: 1 }
actors:
  dev:      { type: agent, role: implement, model: "profile:standard", max_turns: 40, max_minutes: 30 }
  reviewer: { type: agent, role: verify,    model: "profile:standard", max_turns: 20, max_minutes: 15 }
  owner:    { type: human, group: maintainers, sla_hours: 24 }
states:
  inbox:       { display: Inbox, kind: wait }
  in_progress: { display: In progress }
  verifying:   { display: Verifying }
  done:        { display: Done, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
transitions:
  - id: t-implement
    from: inbox
    to: in_progress
    by: dev
    gates: [evidence_present]
    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }
  - id: t-verify
    from: in_progress
    to: verifying
    by: reviewer
    gates: [evidence_present]
    on_fail: { to: in_progress, max_attempts: 2, escalate_to: needs_human }
  - id: t-accept
    from: verifying
    to: done
    by: owner
    timeout_hours: 48
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
```

A person's `group` is the identity provider's. It may name the project the workflow runs in:
`group: "{project}-maintainers"` is answered, in project `iris`, by the people carrying
`iris-maintainers`, and in `graal` by `graal-maintainers`. One workflow shared to the organisation's
catalogue then serves every project, each with its own approvers (S59-01). `{project}` is the only
placeholder.

Validate before you commit it:

```bash
tranibor workflow validate my-workflow.yaml   # add --remote to validate server-side
```

The validator refuses more than syntax: an unreachable state, a retry that can loop forever,
an unknown gate, or **a gate that would have nothing to check** — `outputs_present` on a
transition that declares no `outputs:`. If you mean it, say so: `params: { allow_empty: true }`.

**What the platform does is written, not named.** A system transition says what the platform does
when it takes it — `does: open_pr` opens the ticket's pull request, `does: merge_pr` merges it — and
a production state says so — `production: true`, reachable only by a governed action whose `approval` is
written in the workflow ([Deploy with Argo CD](#deploy-with-argo-cd)):

```yaml
states:
  review:  { display: In review, kind: wait }
  live:    { display: In production, terminal: true, production: true }
transitions:
  - { id: t-open, from: verifying, to: review, by: ci, does: open_pr }
```

Before this, the *name* of the target state carried the effect (`pr_*` opened, `merged*` merged,
`deployed_prod*` was production): renaming a state silently changed what the workflow did, or
lifted the production lock. Those names are still read, so a published workflow keeps its
behaviour, but the validator warns (`workflow.implicit_effect`), and a rename from the console
first writes the effect down.

**What is merged is what the merge transition's gates judged.** `does: merge_pr` merges the pull
request at the commit the transition's own gates ruled on ([ADR 0171](adr/0171-what-is-merged-is-what-was-judged.md)).
A gate on an earlier step ruled on the branch as it stood then, and a commit may land before the merge:
declare on the merge transition the guarantees that must hold on what is merged. A head that moved since,
or a connector that cannot name a commit, merges nothing and does not fail the work item: it escalates
(`head_moved` / `merge_unpinned`, [ADR TRANIBOR-11](adr/TRANIBOR-11-a-refused-merge-escalates-the-work-item.md)), and a
person resumes it with "Replay the stage" (`rerun_stage`), not `mark_agent_ready`: the gates then judge the
head as it stands.

```yaml
  - id: t-merge
    from: review
    to: integrated
    by: ci
    does: merge_pr
    gates:
      - ci_green
      - no_secrets
      - { name: diff_size_max, params: { files: 60 } }
      - { name: scope_respected, params: { over: work_item } }
    timeout_hours: 48
    on_fail: { to: in_progress, max_attempts: 3, escalate_to: needs_human }
```

`no_secrets`, `diff_size_max`, `docs_updated`, `markdown_sections` and `adr_number_free` read the work
item's whole diff at that commit, whichever step ran last: use the parameters of the step that first
asked them (a size limit then counts what the later steps added). `scope_respected` says which change
it reads. As a step declares it, it judges what that step's run wrote; on a transition the platform
takes there is no such run, and the validator warns (`workflow.run_scope_on_system_step`). With
`over: work_item` it judges the whole diff and no run: every file under a path the policy forbids
(`scope.deny_paths`) is refused, and every file outside `paths` when you give them
(`params: { over: work_item, paths: ["docs/adr/**"] }`). It does not read the work item's own allowed
paths — a step sets them and a later one may narrow them — so without `paths` only the forbidden ones
are held: name in `paths` what the workflow may merge, or forbid in the policy what it may not. A
refusal follows the transition's `on_fail`, once the pull request's pending checks have answered. The
validator warns about a transition that merges and reads no diff (`workflow.no_diff_gate_at_merge`).

**A pull request can be opened as a draft.** By default `does: open_pr` opens the pull request ready
for review. `pull_request: { draft: true }` on the same transition opens it as a draft:

```yaml
  - { id: t-open, from: verifying, to: review, by: ci, does: open_pr, pull_request: { draft: true } }
```

It only says how the pull request is *born*. A pull request already open on the work item's branch
(the transition taken again after changes were requested) keeps its state: a person who marked it
ready for review is not overruled, and nothing marks a draft ready for you. Without the key, the
platform marks the pull request ready each time, as before. Only a `system` transition that opens
the pull request may carry `pull_request:` (`transition.pull_request_without_open_pr`). The `github`
SCM opens a GitHub draft pull request, and the `fake` SCM records `draft`. There is no GitLab SCM
adapter yet (`scm` is `github` or `fake`), so there are no draft merge requests.

**How a terminal state ends the work item is written too.** A terminal state is a success unless it
says otherwise: `outcome: declined` for a request turned down, `outcome: cancelled` for one dropped.
The console shows only a success green; a declined state is shown in red, a cancelled one in grey, on
the board, the ticket and the project page. Only a terminal state may declare an outcome:

```yaml
states:
  applied:  { display: Applied, terminal: true }                        # outcome: success, implied
  declined: { display: Declined, terminal: true, outcome: declined }
  dropped:  { display: Handed back, terminal: true, outcome: cancelled }
```

**The next step can depend on what the agent answered** ([ADR 0106](adr/0106-a-workflow-chooses-its-next-step-from-the-agent-s-answer.md)).
Ask the agent for the answers you route on, as outputs, and put a `when` on the transitions that
leave the state it lands in. The first transition whose `when` holds is taken; one without `when` is
the default:

```yaml
transitions:
  - id: t-develop
    from: todo
    to: checkpoint
    by: developer
    outputs: [done, findings, confidence]   # "develop it, then answer: finished? findings? how sure?"
  - { id: t-again,  from: checkpoint, to: todo,   by: platform, when: { done: false } }
  - { id: t-unsure, from: checkpoint, to: unsure, by: platform, when: { confidence: { lt: 0.6 } } }
  - { id: t-fix,    from: checkpoint, to: fixing, by: platform, when: { findings: { gt: 0 } } }
  - { id: t-finish, from: checkpoint, to: done,   by: platform }
```

A condition is a value (`outcome: pr`), a list of values (`outcome: [pr, reply]`), or comparisons
(`equals`, `in`, `not_in`, `gt`, `gte`, `lt`, `lte`); every condition of a `when` must hold. Numbers and
booleans written as strings (`"0.85"`, `"false"`) compare as numbers and booleans; an output the stage
did not write never matches, so an agent that says nothing takes the default. The validator refuses a
`when` that names an output no transition declares (`when.unknown_output`) and a state whose exits all
have a `when` (`when.no_default`).

**An output the step writes only when it applies** is declared in `optional_outputs` ([ADR
0331](adr/0331-a-transition-s-when-reads-the-work-item-s-values.md), amendment of 2026-12-21). Every name in
`outputs` is required: a `done` result without it is sent back to the agent, then fails the step, and
`outputs_present` refuses it. A name in `optional_outputs` is told to the agent as optional ("write it when it
applies, else leave it out or `null`"), never required, and declared for `when`: a value missing or `null`
makes a condition on it not hold, so the default is taken. A triage that closes the duplicates it finds:

```yaml
transitions:
  - id: t-triage
    from: inbox
    to: triaged
    by: triager
    outputs: [size, risk]
    optional_outputs: [duplicate_of]        # the key of the open work item it duplicates, when it found one
  - { id: t-close-duplicate, from: triaged, to: duplicate, by: platform, when: { duplicate_of: { not_in: [""] } } }
  - { id: t-to-spec, from: triaged, to: specifying, by: platform }
```

The step that may write it and stays silent takes the default: an earlier value of `duplicate_of` on the
work item never stands in for its answer. A written optional output is stored like a declared one, and
the next steps read it. A name is never in both lists (`optional_outputs.also_required`); an optional
output takes an inline type only (`output_types` `markdown` or `json`; a file is a deliverable the step
owes: `optional_outputs.file`); `artifacts:` may describe it like any output.

**`when` reads the work item's values, the last stage's answer first** ([ADR
0331](adr/0331-a-transition-s-when-reads-the-work-item-s-values.md)). A name the last stage's step declares, or
wrote, is read from that answer alone (a silent agent still takes the default). Any other name is read from the
latest version of the output of that name a step of the work item produced in its current pass, when it is a
single value (a text of at most 200 characters, a number, a boolean): the triage's `risk` and `size` at the pull
request, four steps later. So a project can let the platform approve a low-risk small change and keep the
maintainer for the rest:

```yaml
  - { id: t-open-pr, from: notes_written, to: awaiting_pr_approval, by: platform, does: open_pr }
  - { id: t-approve-low-risk, from: awaiting_pr_approval, to: pr_approved, by: platform, when: { risk: low, size: S } }
  - { id: t-approve-pr, from: awaiting_pr_approval, to: pr_approved, by: maintainers, on_reject: addressing_review }
```

No policy requires a person on a step: `approvals.*`, `delivery.approvals.merge` and
`review.require_human_for_risk` are refused when written (ADR 0101), a person's approval is the workflow's human
step, and saving the workflow is a maintainer's gesture. When the maintainer is asked, the request of the step
after `open_pr` carries `change_brief` in its payload: the risk, the size, each step's verdict and each review's
`## Suggestions`, read from the work item's artifacts, which the console shows above the buttons. It does so for an
approval and for a task alike: a human step with a form (and an attestation) is asked as a task.

The approval of any other work a step judged carries it too: when a step that leads to the state the person decides in
declares a verdict (`spec_verdict`), its brief holds that step's answers. **The brief says what the judging steps
recommend**, `approve` or `send_back`, with the reason of the one that decides (its run's summary); a second look at the
same thing replaces the first. Nothing is recommended without a reason, without a verdict, or on a verdict that is
neither a pass (`approve`) nor a refusal (`changes_requested`). It decides nothing and ticks no attestation.

Validation codes are English (ADR 0046). The window in which `workflow.implicit_effect` and
`gate.nothing_to_check` also carried their former spellings ended in S45-02. The last one, for
`role.playbook_not_found`, ended with 0.23.0: since 0.24.0 an issue carries no `deprecated_code`;
match on `code`.

The console's **workflows** tab (`/p/<slug>/workflows/<name>`) shows each workflow four ways:
the process (each transition in plain words), the map (one lane per kind of actor), the YAML
editor (it validates as you type) and the version history. The map is keyboard-navigable: Tab
reaches the states in reading order, ← and → follow transitions, ↑ and ↓ move between states,
Home and End jump to the ends, Enter opens the state for editing. The state under the cursor is
described below the map, with its outgoing transitions, actors and gates — that sentence is what
a screen reader announces.

### Project settings

`/p/<project>/settings` reads as sections, with an in-page navigation (a strip on small screens, a sticky
list from `lg` up): **Readiness** (on top), **General**, **Connections**, **Agents & models**, **Guardrails**,
**Notifications**, **Tools**, **People**, **Knowledge & memory**, **Danger zone**.

- **Readiness** is the list above, drawn from `GET /projects/{id}/readiness`: a summary ("9 of 13 ready, 3
  to check"), the items grouped by section, and a *Fix* link to the section or page that fixes each open
  one. When the viewer cannot fix an item it says whom to ask (a project owner, the organisation admin, the
  platform operator, or "done outside Tranibor") instead of the link. The overview's *Getting started* card
  is the same list and disappears when nothing is to do.
- **General**: name, template (read-only, with "a newer version exists" when the manifest has one),
  environments, labels, the repository (URL, default branch, language, branch prefix, clone depth, the Git LFS
  files to fetch, its name in the project), the other repositories (see [A project with several repositories](#a-project-with-several-repositories)),
  the measured checks (test, lint, typecheck commands) and definition-of-done facts (a fact name and the command
  that proves it). One Save for the section.
- **Notifications**: the notify connector's state (it is configured in Connections), the Slack channel and
  the e-mail addresses (`notify.slack_channel`, `notify.emails`).
- **Agents & models** also holds the default backend (a select over the backends the deployment runs) and
  the allowed backends. To choose `claude-code` or `opencode` for a whole project, set it here; allowing one alone
  makes it the only one that runs. For one agent, set **Backend** in a new version of it; for one step, write
  `backend:` in the workflow's actor. The step wins over the agent, and the agent over the project's default; a
  backend the project does not allow is refused when the stage starts. **Tools** has a checkbox per catalogue tool and an explicit *open the whole catalogue*
  (`*`); the groups a tool is open to are read-only (only `tools:grant` changes `groups`).
- **People** and **Knowledge & memory** count and link to Members, Knowledge and Memory; nothing is
  duplicated. **Danger zone** suspends or archives the project, each after a confirmation.

Every section saves on its own through `PATCH /projects/{id}`. The console re-reads the project right before
writing and sends the whole configuration with only that section's keys changed, so a section never drops
what another one wrote and `groups` is sent untouched. It also sends the `config_revision` it read (an opaque
digest of the name and the configuration, returned by `GET /projects/{id}`) as `base_revision`: when someone
else saved in between, the PATCH answers 409 `stale_base` (the problem carries `latest_revision`), writes
nothing, and the console reads again, merges again and sends once more; a second 409 shows "Someone else
changed these settings: reload the page". Renaming the organisation also changes the revision, because it
rewrites `config.org`, so a revision read before a rename answers 409 once. API clients may send
`base_revision` too; without it the last write wins, as before. `PUT /projects/{id}/models` locks the project
row the same way, and every `project.update` audit entry lists the top-level configuration keys it changed
(`changes`, each with `before` and `after`) and whether the name changed (`name_changed`).

- **Connections** is a card per connector: an icon (the product's mark when simple-icons has one, vendored
  as CC0 paths in `components/brand-icon-paths.ts`; a capability icon otherwise, including Slack and the
  Microsoft products, which simple-icons does not carry), a title that says what the system is for ("Work
  tracker", "Source code", "Deployment (CD)", "Agent runtime"...), the implementation and where it points
  (`owner/repo`, a GitOps repository; a source-code connector that follows a project with several GitHub
  repositories lists every one it covers, the primary first and marked *Primary*, says by name which ones
  the Tranibor App does not see or has no installation on, and past three folds the rest into "and N more"
  with the ones that need attention shown first; a one-repository project shows one line), its state (see
  above), the workflows that need it, and *Test* and
  *Configure*. *Configure* opens the form in a drawer. A required connector that nothing provides comes
  first. The *Agent runtime* card says "Provided by the platform" when the deployment runs its own
  executor, and lists only the executors the deployment runs (`GET /platform/executors`).
- **Agents & models** holds the model profiles; the evaluated combinations are behind a disclosure.
- **Guardrails** holds the project's policy (YAML behind a disclosure, with a one-line summary of the
  budget) and the operations of the organisation's connectors.
- **Tools** is the tool catalogue.

### A database for the integration tests

A step's sandbox holds the runner and the agent, nothing else: a repository whose integration tests need
PostgreSQL saw them skip there, and the step's evidence read as the whole suite (#3246). A project declares
the services its steps need ([ADR 0312](adr/0312-a-step-says-which-tests-it-could-not-run-its-sandbox-starts-the-services-they-need-and-a-deployment-check-signs-in-with-a-sealed-account.md) §2):

```yaml
sandbox:
  services: ["postgres:16"]
```

The catalogue holds `postgres`, versions 13 to 18; one version per service, four services at most. When the
deployment offers the service (below), every step of the project starts with a throwaway PostgreSQL beside it,
on the pod's loopback, and reads where it is from plain variables: `TEST_DATABASE_URL`
(`postgresql://postgres@127.0.0.1:5432/postgres`), and `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`. Point the
repository's integration tests at `TEST_DATABASE_URL`, as its CI does, and the agent and the step's checks run
them. A service the deployment does not offer is not started: the step runs without it, and its evidence says
how many tests it could not run ("◐ 43 run, 66 not runnable here" on the map, `tests_not_run` in the evidence).
The project's CI stays the gate for what the sandbox cannot run. A step run once the change request is open
waits for that CI before its verdict counts, when the workflow holds `ci_green` ([concepts](concepts.md)).
A step that ran no test command, because it changed no file and none of its guarantees reads one (ADR 0400),
has no test left for the CI to complete and does not wait.

### A deployment check that signs in to the application

The step that checks the application once it is deployed reads what anybody can read. A page or an API behind
the application's sign-in it reports "not observed". A project gives that step a **verification account**
([ADR 0312](adr/0312-a-step-says-which-tests-it-could-not-run-its-sandbox-starts-the-services-they-need-and-a-deployment-check-signs-in-with-a-sealed-account.md) §3):
a connector of the kind `verification`, type `http`, that names the application (`base_url`), how to sign in
(`auth`: `bearer`, `basic` with a `username`, or `header` with a `header`) and the steps that may use it
(`roles`, `verify_prod` when blank), with the test account's secret typed once and sealed.

The step never holds the secret. It gets one more tool, `verification_fetch` (GET or HEAD, an address under
`base_url`), and the platform signs in for it, audits each use as `verification.credential.used` and hands back
the answer with the secret replaced by `[REDACTED]`. No other step of the project, and no other project, is
offered the tool. The setup, step by step, is the connector's procedure: [Let the deployment check sign in to
your application](procedures/connector.verification.http.md), also shown beside the form in the console.

### A project with several repositories

A team whose work spans several repositories (a platform team's `infra`, `diamctl`, `fondation`,
`choregos-deploy`) keeps one project — one policy, one budget, one set of agents — and declares the others
beside its repository ([ADR 0124](adr/0124-a-project-may-hold-several-repositories-a-work-item-works-on-one.md)):

```yaml
delivery:                   # the software-delivery plugin's section (ADR 0181 C2)
  repo:                     # the primary: a ticket that names no repository works on it
    url: https://github.com/acme/infra.git
    name: infra             # optional: the URL's last segment otherwise
  repositories:
    - name: diamctl
      url: https://github.com/acme/diamctl.git
      test_command: go test ./...
    - name: fondation
      url: https://github.com/acme/fondation.git
      default_branch: trunk
```

The repositories, and the GitOps repository (`delivery.gitops`), live in the project's `delivery` section
only: a configuration that writes `repo`, `repositories` or `gitops` at its root is refused (`422`), naming
the section. Each entry takes the fields of `repo` (default branch, language, clone depth, branch prefix,
test, lint and typecheck commands) and a `name`. The configuration is refused with `repositories` but no
`repo`, with two repositories of one name (the primary's derived name included: give `repo.name`) and with
one URL under two names. The console edits them in *General*, *Other repositories*: add, remove, *Make primary*.

**The checks the runner measures** are the repository's `test_command`, `lint_command` and
`typecheck_command`; one left empty falls back to the language's convention (`make test`, `make lint`,
`make typecheck` for Python). A repository that has no such check writes `"-"`: the check is skipped,
not sent to a target the repository lacks (S59-04). The runner image carries `uv` and a Python 3.13 it
manages beside its own 3.12, so a project that develops with uv is checked as its CI checks it
(`uv run pytest -q test/unit`, `uv run ruff check .`); no interpreter is downloaded during a run.

**A step that changed no file runs them only when one of its guarantees reads them** (ADR 0400). A review,
a triage or a plan that writes nothing leaves the three commands out, unless its transition carries
`evidence_present`, `already_fixed_proven`, `coverage_delta_min`, or a fact gate that names `tests_passed`,
`tests_run`, `tests_failed`, `lint` or `typecheck`. The journal then says `dod.commands_skipped`, `lint` and
`typecheck` read `skipped`, and no test fact is measured. The project's `dod.facts` commands always run. A
step that must measure the suite without writing (a tester) is held to `evidence_present`.

**Git LFS files** stay pointers by default (#3254). A repository that keeps large files in Git LFS gets, in a
run's workspace, the small text file git checks out in place of each one; the runner never runs git's
filters, so it downloads none. The agent's task lists them under *Git LFS files*, saying their content is not
there, and the journal says how many (`git.lfs`). A project that needs some of them names them with path
patterns in `lfs_fetch` (`*` for every one), on `repo` or on a repository of `repositories`:

```yaml
delivery:
  repo:
    url: https://github.com/acme/vision.git
    lfs_fetch: ["models/*.onnx", "fixtures/**"]
```

The runner then runs `git lfs fetch` with the run's git token, sent to the repository's own host only (an
object's download link may lead to a storage host, which never gets it) and to the repository's own LFS
address, whatever an `.lfsconfig` of the tree says. It puts each object in place of its pointer only when its
SHA-256 is the pointer's, and never commits it: the file is marked `skip-worktree`, so the pointer is what
the run's commit keeps, and the task lists the file as fetched, its changes not committed. The runner image
carries `git-lfs` with its filter unregistered. An image without it, a server without the object, or a
download refused keeps the pointers: the run goes on, and the task and the journal (`unavailable`) say why.
The console edits the primary repository's patterns in *General* (*Git LFS files to fetch*).

**A ticket's repositories: `fields.repository`.** The field holds a repository's name, or a list of names
(ADR 0275); absent, the ticket works on every repository of the project (`delivery.work_item_scope: all`,
the default) or on the primary alone (`work_item_scope: primary`). A ticket of one repository is the case
this paragraph describes; one of several is walked through below. Everything that talks to git follows it: what the run clones, its branch (with
that repository's prefix) and its pull request, the checks and the review the guarantees read, the diff of
`scope_respected` and `diff_size_max`, the DoD commands the runner measures, the App token (minted for that
repository, through the installation the organisation claimed on its owner) and the repository host the run's
network implies — never another repository's. The field is the platform's, like `fields.tracker`: a workflow's
`metadata.inputs` does not validate it, and no workflow may declare an input named `repository`
(`inputs.reserved`). A ticket gets it

- **at birth**, from whoever files it: the console, the API, the MCP and A2A doors, an HTTP trigger
  (`fields: {repository: /finding/repository}`), a schedule's `fields`, a fan-out child
  (`fields: {repository: "{{ item.repository }}"}`). Since ADR 0275 the field may also be a list of names,
  `["billing-api", "diamctl"]`: the ticket's scope. A name the project does not hold, or more than 10, is
  refused (`422`);
- **from its tracker**, with a label `repository:<name>` when its fields say nothing;
- **from a step**: an agent or job transition that declares `outputs: [repository]`, or a decision step with
  a question named `repository`, sets it when the step succeeds;
- **from a person**, on the ticket's page (*About this ticket*, *Repository*) or `PATCH /work-items/{id}`
  with `{"fields": {"repository": "diamctl"}}`. The ticket's `workspaces` lists its scope, its lead
  (`workspace`) first.

The first step that touches git — a stage that clones, the branch, the pull request — **fixes** the ticket to
its repositories (`documents.repository_fixed`; the page then says "Fixed"). A person may widen a fixed
scope afterwards, and may drop a repository only while the ticket holds no pushed branch and no pull request
there; dropping one it has changed is refused (`409`, `code: narrowing_removes`, `repositories` listed). A
`PATCH` that clears the field keeps the fixed scope (ADR 0275 §2). A tracker label or a step's output
cannot be answered, so an unknown name from them, or one that differs from the fixed repository, is refused
at the next stage instead: the ticket escalates with a configuration refusal that names the repositories the
project holds; set the field, then replay the stage. A change across several repositories is one ticket
(below); a fan-out ([One child work item per element](#one-child-work-item-per-element-then-a-join)) stays the
way to split work that is independent.

**The runner's workspace for a scope of several repositories** (ADR 0275
§3-4, S58-09, S58-11). A stage input whose `delivery.repositories` lists
several repositories is cloned member by member into `<workspace>/<path>/`, each its own git repository
(the workspace's root is none), and the agent works at the root; `task.md` lists the directories. The
project's checks run in each `write` member's directory, a check passing only when it passes in every one;
in each member, a command its own repository declares (`test_command`, `lint_command`, `typecheck_command`,
carried as the member's `commands`, #2915) comes first, then the lead's (the stage's `commands`), then the
language's convention found in its directory; the project's `dod.facts` run at the root. Allowed and forbidden paths, the scope check and the diff are written from the root
(`api/src/x.py`). A `read` member's directory is a forbidden path: the agent's guard refuses a write there,
the scope check reverts one that got through, and one left at publication fails the step (`reason: scope`);
it is never committed nor pushed. Each `write` member with commits is committed and pushed on its own work
branch, one without changes pushes nothing; the result's `delivery.repositories` names each member pushed
(`name`, `branch`, `head`), `delivery.branch`/`commits` stay the lead member's, or the first pushed member's
when the lead pushed nothing, and `reports` holds `start_commit` (the lead's) and `start_commit:<name>`. Each
member is fetched and pushed with the grant of the owner its URL names (`GitToken.grants[]`); a member
reached over the network that no grant covers fails the stage before anything is cloned (`CLONE_FAILED`),
a member on the runner's file system (`file://`, a path) needs none. Without `delivery.repositories`, the
one repository is the root, exactly as before. Files the agent writes at the root, outside every member,
are in no repository and are never delivered.

**The guarantees of a change across several repositories** (ADR 0275 §6, S58-13). Once a ticket of a
scope of several holds a pull request or a pushed branch in some `write` member, its guarantees judge the
whole change at once. The diff is one: each member's files prefixed with its name (`client/src/api.ts`), so
`scope_respected`, `diff_size_max` and the other diff guarantees hold over every repository together (a
run's own writes are read from `start_commit:<name>` in each member). A path pattern written for one
repository keeps working: `docs/**` matches `client/docs/x.md` as well as `docs/x.md` of the primary,
while a pattern that starts with a member's name (`client/docs/**`) matches that member only.
`adr_number_free` runs in each member that adds a record, against that member's own default branch (a number taken in another repository is
free), and a collision fails naming the member. `ci_green`, `review_approved`,
`scans_ok` and `provenance_signed` take the worst member's: a failure in one fails the change, a pending
one keeps it pending, a review approved on one pull request only is not approved, and the verdict names
the member ("CI failure in `client`"). Each evaluation reads every pull request again, so a missed event
on one of them is caught by the next poll. The commit judged in each member is recorded by repository for
the merge, and the `tranibor/scope` and `tranibor/evidence` checks are marked on each pull request at its
own head, with that repository's files. A read-only member, or one the change left untouched, is not
judged. A ticket of one repository is judged exactly as before.

**Merging a change across several repositories** (ADR 0275 §7, S58-14). No forge merges pull requests of
several repositories at once: the merge step takes them one by one, each at the commit its gates judged in
that repository. The order is `delivery.merge_order` (repository names; the ones it leaves out follow), by
default the other repositories in the order the project declares them and the primary last — a library
before the service that uses it. The first refusal stops the merge: a head that moved since the gates
judged it, a conflict, a pull request the forge will not merge. A pull request already merged is never
reverted: the change set reads `partially_merged` and the ticket escalates with a message that names what
merged, at which commit, and what did not. Settle the pull request it stopped at, then start the ticket
again: its gates judge again and the merge goes on from there, skipping the members already merged. When
the forge queues merges (a GitHub merge queue), the merge waits for each member to land before the next,
asking again every five minutes up to the step's `timeout_hours` (24 h without one), then escalates the
same way. A ticket of one repository merges exactly as before.

**One ticket, several repositories, from end to end** (ADR 0275, S58-17). The project `platform` holds
`acme/platform` (its primary), `acme/platform-agents` and `acme/platform-ee`, and says nothing of
`work_item_scope`. Someone files a business need, "Add field X end to end", naming no repository:

1. The ticket's scope is the three repositories (`workspaces: ["platform", "platform-agents",
   "platform-ee"]`); the refiner frames it with workspace-relative paths (`platform/src/**`, ...).
2. The implement stage is handed the three (`delivery.repositories`), each cloned in its own folder. The
   agent changes `platform` and `platform-agents` and leaves `platform-ee` alone: the runner pushes one
   branch in each of the two, nothing in the third.
3. `open_pr` opens two pull requests, each naming the other. The ticket shows its change set (two
   members, `open`) and one `change_request` link per pull request, the primary's first.
4. The merge's gates judge the whole change. A red CI on `platform-agents` fails `ci_green` with
   "CI failure in `platform-agents`" and sends the ticket back to verification; once green, the change set
   merges in order, `platform-agents` first and `platform` last, each at the commit its gates judged.
5. Each pull request's merge webhook reaches the ticket; `scm.pr.merged` is delivered once for the whole
   change set, and the ticket ends merged.

Had the forge refused the primary's merge, `platform-agents` would stay merged, the change set would read
`partially_merged`, and the ticket would wait for a person with a message naming both. The test
`plugins/software-delivery/tests/orchestrator/test_multi_repository_end_to_end.py` plays both runs in
memory, with the real interpreter and the real runner. What it does not play: the network between the
runner and GitHub (each URL is mapped to a local bare repository, and no token is minted), the runner's
HTTP calls to the API (an in-memory client stands in), the forge (`FakeScm`, onto which each push is
mirrored at the commit the runner made), and the refine and verify agents (scripted).

A project may hold several repositories, whatever its first one is: the *New project* wizard asks for the
primary and lets you add the others (a name each, defaulting to the URL's last segment; names and URLs unique).
Where the deployment has a GitHub App, both are picked among the repositories it sees, and the form offers to
install the App on another account; the project is then created with its GitHub source code connector, tested on
each repository (ADR 0298). Otherwise their full URL is entered, whatever
the forge (a short `owner/repo` is refused: it does not say which one), and the connector is set in *Settings, Connections*.
To narrow one ticket to some of the repositories, give `fields.repository` when filing it, `PATCH` it, or
label the tracker issue `repository:<name>`: the ticket's page shows its scope ("All 3 repositories") and its
change set, and has no repository picker (ADR 0275 §10). A webhook from any of the
project's repositories reaches the project (since ADR 0275 §11 the issue of a secondary repository no longer
narrows its ticket to that repository: its scope is the project's default); a repository declared by two
projects routes to neither.

Not covered: the readiness, a template's knowledge bases and the eval cells use the primary.

### Several workflows in one project

A project runs as many workflows as it needs — onboarding and offboarding in an HR project, a
delivery flow and a maintenance flow in a platform team ([ADR 0031](adr/0031-several-workflows-per-project.md)):

```bash
curl -X PUT  $API/projects/acme:hr/workflows/onboarding  -d '{"yaml": "..."}'   # publishes the next version
curl -X PUT  $API/projects/acme:hr/workflows/leaver -d '{"yaml": "...", "create_only": true}'  # creates; a taken name → 409
curl -X PUT  $API/projects/acme:hr/workflow-routing -d '{"default": "onboarding",
  "rules": [{"when": {"labels_any": ["leaver"]}, "workflow": "offboarding"}]}'
curl         $API/projects/acme:hr/workflows                                    # one active version per name; {items, meta}, 50 a page: ?limit=, ?cursor= (ADR 0206)
```

- One version is active per name; every publication adds a version, none is overwritten, and
  restoring an old version publishes it as the next one.
- `library`, `new` and `catalogue` are reserved (S55-15): the console's own pages sit at
  `/p/<slug>/workflows/library` and `/p/<slug>/workflows/new` (and `catalogue` redirects to the
  library), so a workflow of that name could never be opened. Creating or adopting one is a 422
  (`workflow.name_reserved` on `metadata.name`); a workflow already published under one of them keeps
  its next versions. Its page cannot be opened, so the workflows list says so on its card and renames it
  there (S55-18): the active version is published under the new name, the routing that named the old one
  (default, rules, hints) names the new one, and the old name is deactivated — its open tickets finish
  on their version, its history stays under the old name.
- A work item is bound at birth — an explicit `workflow`, else the first routing rule that
  matches its labels or its tracker type, else the default — and **pinned to that version**:
  publishing a new version never moves a running item.
- **A small model may choose** ([ADR 0116](adr/0116-a-small-model-may-route-a-work-item.md)). The
  routing's `strategy` is `labels` (the rules alone, the default), `rules_then_llm` (the rules,
  then the model when none matched) or `llm` (the model alone). The model reads the item's title,
  body, labels and type and, for each active workflow, its `metadata.description` and a `hints`
  entry (at most 500 characters); it may only name an active workflow, and an unknown name, no
  answer, an error or a refused model leaves the item to the default. It is the organisation's
  `cheap` tier, which the model catalogue must enable for the `route` usage; each call is one
  `route` line in the costs, and the work item keeps `documents.routing` (`by`, `reason`, `model`).
  `POST /projects/{id}/workflow-routing/preview {"title": …, "body": …, "labels": […]}` says where an
  item would be born and why, without creating it. A `PUT` that leaves out `strategy` or `hints`
  keeps them.
- **A decision model may choose instead** ([ADR 0121](adr/0121-a-decision-is-a-step-recorded-and-measured.md),
  S52-08). When the organisation's catalogue enables an entry for **both** `route` and `decide`
  (the first by name when there are several), that model routes in place of the `cheap` tier. It is
  asked one `choice` question on the gateway's `/v1/systemone`: the item is the state, and each
  active workflow is an option with its description and hint. It always answers one workflow and the
  probability of that answer. `min_confidence` (0 to 1, `null` by default) sets how sure it must be:
  below it, the default takes the item and the reason says so (`the decision model chose … with a
  probability of 0.42, below the project's minimum of 0.50`). A chat model answers no probability
  and is never held to the minimum. `documents.routing` and the preview carry `confidence`. A `PUT`
  that leaves out `min_confidence` keeps it; `null` clears it.
- **Re-routing, and how good the routing is** ([ADR 0123](adr/0123-a-work-item-may-change-workflow-and-routing-is-measured.md),
  S52-11). `POST /work-items/{id}/actions {"action": "reroute", "workflow": "offboarding", "reason": …}`
  moves a work item to another active workflow of its project, at that workflow's initial state
  (developer role, audited `workitem.reroute`). It is accepted while a person is asked — the request is
  closed as superseded, judging nothing — and before the work item started; it is refused (409) while a
  run is in progress (stop the work item or let the run finish), once the work item ended, and to the
  workflow it already follows. A routing by a decision model is recorded in the decision ledger
  (`source: router`, `step: routing`, `question: workflow`, no run): the model's answer, its probability
  and the workflow the item was given. It is **right** when the answer is the workflow a person
  re-routed the item to (the first re-route) or, with no re-route, the one it ended in. A re-route to the
  model's answer after the threshold sent the item to the default counts the model right: the threshold
  was too high. A work item cancelled without a re-route is not observed, and how an item ended does not
  judge its routing (a declined access request was not misrouted). Not detected: a person who handles a
  misrouted item in the wrong workflow without re-routing it (read as agreement), a move by hand in the
  tracker. `GET /projects/{id}/workflow-routing/calibration?target=0.9` measures it as a step's
  calibration below, beside the project's `min_confidence`. In the console (S52-12), an open ticket's
  page offers **Change workflow** beside Pause and Stop to whoever holds a role above viewer, with the
  API's refusal shown in place; the project's **Workflows** page shows **How good the routing is** once
  the strategy asks a model, the minimum confidence compared with the suggested threshold.

  ```bash
  curl -X POST $API/work-items/$ID/actions -d '{"action": "reroute", "workflow": "offboarding",
    "reason": "a departure, not an arrival"}'
  ```

  Add `platform/decide` in **Administration › Models** first, with the usages `route` and `decide`. By API, that takes
  your session, or a deployment that lets a token open a model (*For some projects only*, below):

  ```bash
  curl -X POST $API/orgs/acme/models -d '{"model_name": "platform/decide", "usages": ["route", "decide"]}'
  curl -X PUT $API/projects/acme:hr/workflow-routing -d '{"default": "onboarding", "rules": [],
    "strategy": "rules_then_llm", "min_confidence": 0.5}'
  ```

  ```bash
  curl -X PUT $API/projects/acme:hr/workflow-routing -d '{"default": "onboarding", "rules": [],
    "strategy": "rules_then_llm", "hints": {"offboarding": "leavers, departures, last day"}}'
  ```
- `PUT /projects/{id}/workflow` remains, as the alias of the default workflow.
- A stack template ships them to every project born from it, in its `manifest.yaml`:

  ```yaml
  defaults:
    workflows: [workflows/onboarding.yaml, workflows/offboarding.yaml]   # or template:<name>@<v>
    default_workflow: onboarding
    routing:
      - { when: { labels_any: [leaver] }, workflow: offboarding }
    policy: preset:team
  ```

  It may also ship the knowledge bases its agents read (`defaults.knowledge`, see
  [Knowledge bases from a template](#knowledge-bases-from-a-template)).
  A path is read from the template's folder and may not leave it; a template published through
  `POST /templates` has no folder, so it ships core workflows only (`template:<name>@<v>`). A
  template that names a workflow it does not ship, or ships an invalid one, creates no project
  (`422`). The singular `workflow:` of older manifests still works.
- The default and a routing target cannot be deactivated; a deactivated workflow takes no new
  item, and its pinned items finish on their version.
- In the console, the project's **workflows** page does the same: **make default** and
  **deactivate** on each workflow (both confirmed; deactivate is offered only when the workflow is
  neither the default nor a routing target, and says why otherwise), and a **routing** card that
  chooses the default and the strategy, adds, edits in place, orders and removes rules (any of
  these labels, all of these labels, a type), writes each workflow's hint for the model and the
  minimum confidence of a decision model, as a draft saved in one gesture; **Try the routing**
  shows where a request would land, which model chose and how sure it was. A new workflow cannot take the
  name of an existing one: publishing it would replace that workflow's active version.
- **Moving a running item to another version** is explicit:

  ```bash
  curl -X POST $API/work-items/ACME-12/actions \
    -d '{"action": "migrate", "workflow_def_id": "<id>", "state_mapping": {"triage": "request"}}'
  ```

  The API checks that the version belongs to the project and that the item's current state exists
  in it, or is mapped — `422` otherwise, and nothing is sent. An item running an agent answers `409`:
  pause it, let the run finish, then migrate. An item waiting for a person migrates as a re-route does
  ([ADR 0308](adr/0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md) §6): the
  request is closed as superseded, and when the state it arrives in leaves by a person's step (an
  approval, a task), that step is asked at once. A parked item moves at once, its pin follows the new
  version, and its timeline shows "moved to the workflow …" (`workitem.migrated`); if its state changed in
  between, the migration is refused (`workitem.migration_refused`, on the timeline too) and the item carries
  on, on its own version. A **paused** item migrates at its resume, not before: a `migrate` or a `reroute`
  sent to it answers `202`, its request (if a person is asked) stays open, and until the resume the work
  item's `pending_migration` names the workflow, who asked and when — its page says "Moves to the workflow
  … when it resumes". An item nobody started yet moves the same way, under the same checks, and stays
  unstarted: no agent runs.

### The workflow catalogue

A project can adopt a workflow instead of writing one ([ADR 0111](adr/0111-a-workflow-catalogue.md)).
The catalogue lists, for an organisation, the platform's workflows (`core`, including
`default-request`, which needs no repository — [ADR 0110](adr/0110-a-project-without-a-repository-gets-a-workflow-that-delivers-no-code.md) — and `decision-triage`, where a decision model classifies each request, the platform routes what it is sure of (`deliver` or `clarify` at 0.85 or more) and a person decides the rest; declining is never automatic, and the organisation's catalogue must enable a model for `decide` before a project can adopt it — [ADR 0121](adr/0121-a-decision-is-a-step-recorded-and-measured.md)),
every workflow of the deployment's templates (`template:<name>`), those of the templates its installed
plugins brought (`plugin:<name>`, the external catalogues) and the ones it shared from its projects
(`org`).

The core's own catalogue (S59-02) is ready to adopt; each workflow names agents of the built-in
catalogue (the `software-delivery` plugin the platform ships), installed on adoption:

| Workflow | For | Human decisions | Production |
|---|---|---|---|
| `dev-feature` | a feature, end to end: specification, read by another agent before a person approves it and corrected once if needed, plan, implementation, tests, documentation, code and security reviews, release notes | specification (`product-owners`), pull request (`maintainers`), when to deploy (`release-captains`), the deployment's plan (`approver`) | [Argo CD](#deploy-with-argo-cd), checked by an agent |
| `dev-fix` | a small, low-risk bug fix | none unless something goes wrong | — (merged) |
| `hotfix` | an urgent production fix | pull request (`maintainers`, 2 h), when to deploy (`release-captains`, 1 h), the deployment's plan (`approver`) | [Argo CD](#deploy-with-argo-cd), checked by an agent |
| `refactoring` | technical debt without behaviour change: plan, QA with mutation testing | pull request (`maintainers`) | — (merged) |
| `dependency-upgrade` | newer versions of dependencies, with a supply-chain scan that must approve | pull request (`maintainers`) | — (merged) |
| `vulnerability-fix` | a CVE, a secret, an exploitable flaw: supply-chain scan and security review both approve | pull request (`maintainers`), when to deploy (`release-captains`), the deployment's plan (`approver`) | [Argo CD](#deploy-with-argo-cd), checked by an agent |
| `code-audit` | architecture, quality, tests, debt and risks, with evidence; read-only | acceptance (`product-owners`) | — |
| `security-audit` | scanners interpreted, code security review, licences and personal data; read-only | acceptance (`security`) | — |
| `ux-audit` | screens or a journey against the design system and WCAG; read-only | acceptance (`product-owners`) | — |
| `documentation` | documentation written, checked to have really changed, reviewed | pull request (`maintainers`) | — (merged) |
| `architecture-decision` | one ADR in MADR 4 format, researched and critiqued | decision (`architects`) | — (merged) |
| `spike` | a question answered with options and evidence; read-only | acceptance (`product-owners`) | — |
| `incident-postmortem` | timeline, root causes and actions, blameless; read-only | acceptance (`maintainers`) | — |

`default-simple` and `full-auto` end at the merge; `advanced` deploys with Argo CD, like `dev-feature`. A workflow
that ends at the merge deploys once you add [Deploy with Argo CD](#deploy-with-argo-cd) after it. A group may name the project (`{project}-maintainers`, S59-01): an organisation that
shares one of these with its own groups serves every project with its own people.

```bash
curl "$API/orgs/acme/workflow-catalogue?q=hr&needs_workspace=false"   # any member; one page, `meta.next_cursor` for the next
curl -X POST $API/projects/acme:hr/workflow-adoptions \
  -d '{"source": "template:joiners-leavers", "name": "onboarding", "as": "joiners", "make_default": true}'
curl -X POST $API/orgs/acme/workflow-catalogue \
  -d '{"project": "hr", "name": "joiners"}'               # org_admin: shares the active version
```

- Each entry says what it **requires** (computed by the engine, never declared), whether it
  **needs a repository**, the human groups it declares, and where each agent it names resolves:
  `org` (the organisation's own), `plugin` (installed by a plugin), `remote` (A2A), `catalogue`
  (the platform's catalogue: installed on adoption) or `unresolved`.
- **Adopting** publishes the entry as a workflow of the project with `source: catalogue` and its
  `origin` (`template:joiners-leavers/onboarding@1`); `as` renames it, every other byte of the YAML
  kept. A name taken by another workflow is a `409`; adopting the same entry again publishes the next
  version. An agent that resolves nowhere is a `422` naming it: adopting **never installs a plugin**,
  an organisation administrator installs it first.
- **Sharing** copies one version: later edits in the project do not reach the catalogue until it is
  shared again, and each share of a name is the entry's next version.
- An adopted workflow whose entry has a newer version (or is gone) turns the readiness item
  **Adopted workflows up to date** to *check*; nothing is applied on its own.
- In the console: **Browse the catalogue** on the project's workflows page (a project without a
  repository opens on the workflows that need none, and each card previews what the project would
  still need), and a **Workflow** choice in the project wizard when no template is chosen.

### Bringing a project to a newer template version

A project receives its template's workflows once, when it is born; a newer template version does
not reach it by itself. To adopt one (for instance `dev-complex` version 2 of
`github-software-delivery` 1.1.0, which adds a documentation step), publish the template's YAML as
the workflow's next version, from the console's YAML tab or the API with the version you are
replacing as `base_version`; the catalogue agents the workflow names install themselves
(ADR 0040). The running Tranibor must already know the gates the YAML uses, or validation refuses
it.

```bash
curl -X PUT "$API/projects/acme:dev/workflows/dev-complex" \
  -H "Content-Type: application/json" \
  -d "$(jq -n --rawfile y dev-complex.yaml '{yaml: $y, base_version: 1}')"
```

Running items stay pinned to their version until they are migrated (see above); every state of
the old version exists in the new one, so no `state_mapping` is needed.

**The versions whose merge transition holds the diff guarantees** (ADR 0171) are `default-simple` 2,
`full-auto` 3, `advanced` 4, version 2 of the core's `dev-feature`, `dev-fix`, `hotfix`,
`refactoring`, `dependency-upgrade`, `vulnerability-fix`, `documentation` and
`architecture-decision`, `dev-simple` 3, `dev-complex` 3 and `study` 2 of `github-software-delivery`
1.1.1, and `governed-delivery` 2 of `software-delivery-governed` 1.0.1. A project created on an
earlier image keeps the version it stores, whose merge transition does not carry them, until the
newer one is published in it:

- a project born from a template: its readiness item `workflow-template` turns to *check* and names
  the file; publish it as above (`tranibor workflow push <project> <file>`);
- a workflow adopted from the catalogue: **Adopted workflows up to date** turns to *check*; adopt the
  entry again, which publishes the project's next version;
- a project created without a template, which received `default-simple`: nothing says so. Take the
  text from `GET /workflows/templates` and publish it the same way.

A workflow someone edited in the project is theirs: add the gates to its merge transition by hand.
Work items in progress finish on the version they were born in, with the merge transition it had,
unless you migrate them; no state changed, so no `state_mapping` is needed.

### Editing a workflow without rewriting it

The console's map and process view change a workflow through typed operations, grafted into the
YAML text: everything else — comments, quoting, flow or block style — stays byte for byte
([ADR 0031](adr/0031-several-workflows-per-project.md)). The same call is open to any client:

```bash
curl -X POST $API/workflows/edit -d '{"yaml": "...", "operations": [
  {"op": "add_gate", "transition": "t-implement", "gate": "ci_green"},
  {"op": "rename_state", "from": "triage", "to": "intake"}]}'
```

| Operations | On |
| :-- | :-- |
| `add_state`, `remove_state`, `rename_state`, `set_state` | states — a rename follows every reference |
| `add_transition`, `remove_transition`, `set_transition` | transitions, by `id` |
| `add_gate`, `remove_gate` | a transition's guarantees |
| `add_actor`, `remove_actor`, `set_actor` | actors |
| `set_workflow` | `metadata.description`, `metadata.inputs` (the work item's fields), `metadata.catalogue`, `initial` |

`style: "block"` on a `set_*` writes a nested value (a human `task`, an `action`, a `spawn`, the
fields) as indented lines, so the diff reads one field per line; a value already written in block style
is replaced whole, and the inverse puts its exact lines back
([ADR 0112](adr/0112-the-map-edits-a-whole-workflow.md)). The last state, actor or transition of a
workflow cannot be removed: add another first.

The answer carries the edited `yaml`, its unified `diff`, the validation and the graph, and the
`inverse` operations, which give back the original bytes. Nothing is saved: the console saves
with `PUT /projects/{id}/workflows/{name}` and the `base_version` it read. A state or an actor
still named elsewhere cannot be removed (`422`); renaming a state whose name carried an effect
(`pr_*`, `merged*`, `deployed_prod*`, in a workflow written before effects were explicit) first
writes that effect down — `does` on the system transitions that reach it, `production: true` on the
state — so the rename changes nothing the workflow does, and `notices` says so.

In the console, a click on a state or a transition of the map — or **edit** on a step of the
process view — opens its panel. A state has its label, its name, a new transition (to a state
that exists, or to a new one) and its removal; a transition has who moves it, its guarantees, its
time limit and its removal. Each change is one operation. The map and the process view redraw
from the same draft, which shows its last diff and undoes change by change (undo replays the
inverse). Nothing is saved before **publish**, which sends the text with the version that was
read: if someone published meanwhile, the console says so (`409`) instead of overwriting.
**add a step**, at the end of the process view and beside the map, adds a transition from any
state to an existing or a new one without choosing a state first. The draft survives a detour
through another page of the console (it is kept for the browser tab), and **discard** asks first.

Since [ADR 0112](adr/0112-the-map-edits-a-whole-workflow.md), nothing needs the YAML tab:

- **Actors**, beside the map: add an agent picked from the organisation's agents and the platform's
  catalogue (one not installed yet is installed when the workflow is published), people of a group with
  their delay, a job (a command, no model) or the platform; remove one no transition uses.
- **A transition's other fields**, in its panel: what it reads and writes, where a failure or a
  person's refusal goes, what the platform does (open or merge a pull request), a
  **task a person does** (title, instructions, the fields they fill — declared as the work item's fields in
  the same gesture — and what they attest), a governed action (its effects as JSON), a fan-out into
  child work items.
- **Workflow**, beside the map: its description, the state a request starts in, and the fields a
  request carries, as rows (a field this editor cannot describe is kept as written).
- **Drawing a transition**: in the list view, drag a state onto another; the add-transition form opens
  with both ends filled, and nothing is written until it is confirmed. The "add a step" form does the same
  from the keyboard.
- **A workflow born on the map**: **new workflow** offers `blank` (one person, to do → done) beside the
  platform's workflows, and opens the map; adopting from the catalogue opens it too.

### What each step shows

The process view describes every step from the workflow's YAML (`process` in the validation
answer and on the ticket's journey):

- **Who**: for an agent step, the registry agent it names (`agent`, `slug` or `slug@N`, which is
  not the actor's key), its role and model; for a person, the group and the SLA; for a job, the
  command and the image.
- **Reads**: the `inputs` of the transition. The map's artifact flow says where each comes from:
  another step, a person's rejection reason, a work item field, or nothing (`missing`).
- **Produces**: the `outputs`, typed when `output_types` declares a file type (the process's
  `optional_outputs` lists the optional ones apart; the console does not draw them yet), and
  `writes_workspace` for an agent or job step whose transition carries a gate that reads the diff
  (`scope_respected`, `no_secrets`, `diff_size_max`, `markdown_sections`, `adr_number_free`): it
  changes the work item's branch even though it lists no output.

In the console, the **Process** tab shows this as a card per step: the agent's name (a link to
`/agents/<slug>`) with a chip, "v1 · pinned", "v3 · latest", "not installed: installs when this
workflow is published", "unknown agent" or "unavailable: …"; a person's group and SLA; a job's
command; **Reads** with the source of each document ("from *Tested* (`t-test`)", "a person's
rejection reason", "a work item field", or "nothing produces it" as a warning, with what follows:
the step reads it empty, and a step reading `allowed_paths` that nothing produces may change any
file — the stage gives it `**` unless the work item was filed with paths of its own); **Produces**, with
"changes on the work item's branch" for a step that writes code. On the **Map**, each box carries
one line, "→ spec_markdown, allowed_paths" or "→ branch", and an **Artifacts** table under the
diagram lists each document with its type, its producers and its readers; hovering or focusing a
row outlines those boxes. Choosing a box shows the same card above its editor.

The map also says what the shape alone did not:

- a platform box lists what it **waits for** ("waits for: ci green, review approved") rather than
  empty boxes, and every dashed arc carries its reason ("if rejected", "on failure");
- each state's label starts with how many open work items wait there ("2 open · Ready"), and the
  step card says how long they have waited — since the longest-waiting one last entered that state
  ("2 work items wait in “Spec to approve”, the longest for 3 d.") — and what the step's runs did over
  30 days: count, successes, failures, cost, median duration
  (`GET /projects/{id}/workflows/{name}/activity`, `states[].waiting_since`);
- a person step lists who carries its group and strikes those whose role cannot answer in the
  project; a group nobody carries is said, since the step then waits for an organisation
  administrator (`GET /projects/{id}/groups/{group}/members`, needs `member:read`);
- the transition editor names what each actor is ("owner — person · product-owners", "dev —
  built-in agent · implement"), says each guarantee in words with its threshold — the platform's
  defaults when the workflow sets none, e.g. `diff_size_max`: at most the policy's files and lines
  for the work item's size —
  (the process view's `gates[].detail` and `gates[].asynchronous`), and says in one sentence how
  long the step waits: a person's group is reminded at the SLA (24 h when none is set) and, with no
  decision by `timeout_hours` (else three times the SLA), the item goes to the workflow's
  `on_timeout`, else to `on_reject` as if rejected, else stays where it was (silence is not a
  refusal: an `on_reject` used to take it, and the agent ran again with nothing new, #2513); a
  guarantee that waits for the CI or a review waits up to `timeout_hours` (24 h by default);
- the "Default" chip is neutral: the project's default workflow is the one a work item runs unless
  it names another or a routing rule sends it elsewhere.

`graph.artifacts` is the artifact flow: one entry per document with `produced_by`, `read_by`,
`origin`, `context` (given to every agent stage) and `in_change_request`.

Which agent version a run would load for those references, through the runtime's own resolver
(an explicit `@N`, else the project's pin, else its channel, else production: see
[Release an agent](#release-an-agent-eval-testing-production)), is read, without changing
anything, with:

```bash
curl "$API/projects/$PROJECT/agent-resolution?ref=developer&ref=spec-writer@2"
# [{"ref": "developer", "slug": "developer", "status": "resolved", "version": 1, "pinned": true, ...},
#  {"ref": "spec-writer@2", "status": "not_installed", "in_catalogue": true, ...}]
```

`status` is `resolved`, `not_installed` (the organisation has no such agent; `in_catalogue` says
whether publishing the workflow installs it) or `unavailable` (it exists but a run would not
start: draft, retired, expired, disabled; `reason` has the runtime's own words). One to 64
`ref` parameters.

### When the platform restarts during a step

An agent runs in its own pod, so a rolling update of the platform does not stop it. The calls the runner makes at
the start and at the end of a step go through the platform, and it waits them out
([ADR 0402](adr/0402-a-step-waits-out-a-platform-restart-for-its-clone-its-push-and-its-result.md)):

- **The clone, the fetches and the push** that the network cut (connection refused or reset, timeout, a proxy that
  does not answer, a 5xx) are tried again for up to about five minutes. The run's journal shows each retry
  (`git.retry`). A refusal of the forge (authentication, non-fast-forward, protected branch, a hook that declines,
  repository not found) is never tried again.
- **The result and the journal's last batch** are posted again until the API answers, for about two and a half
  minutes. Posting twice has no second effect: the API records the first result and answers `already_recorded` to the
  others.
- **A clone the network cut for good** does not use up an attempt of the step: the run ends as a platform error, and the
  step is given back (at most three times, then it counts).
- **A push that failed for good ends the step `failed`** with the reason `push_failed`, never `done`. Its summary says
  `nothing of this attempt is on the remote`. The next attempt starts from the work branch as the remote has it: the
  earlier steps' work, and the repositories of a scope that did leave, not the commits of the attempt whose push failed
  (except where the workspace's volume survived the pod). A step that failed or asked a question for its own reason
  keeps that reason and status; the summary gets the note.
- In a scope of several repositories every repository is still pushed, and the step fails if any did not leave; the
  summary names each.

### Workflows outside software

The same engine carries work that has no repository. Name your own roles, bring your own
playbooks, and use the gates that do not speak of code:

```yaml
actors:
  sourcer: { type: agent, role: sourcing, model: "profile:standard" }
transitions:
  - id: t-sourcing
    from: request
    to: sourcing
    by: sourcer
    outputs: [profiles]
    gates:
      - name: outputs_present
      - name: evidence_facts
        params: { keys: [profiles_kept], min: { profiles_kept: 1 } }
```

`evidence_facts` reads what the agent **counted**, not what it narrated, and `min` refuses a
polite zero: finding nobody is said by failing the step. `demo/workflows/staffing.yaml` is a
complete example that runs on the same deployment as the software one, with no code change.

**What a step checked is shown under it** (ADR 0316). An agent writes each verification it made in
`evidence.checks` of its result, a job in its `job.json`:

```json
{"evidence": {"checks": [
  {"name": "sast", "label": "Static analysis", "outcome": "passed", "passed": 0, "total": 0},
  {"name": "gdpr", "label": "GDPR clauses", "outcome": "failed", "passed": 11, "total": 12,
   "detail": "no retention period"}
]}}
```

`outcome` is `passed`, `failed`, `warning` or `info`; `passed`, `total` and `detail` are optional. The journey
map shows the worst two under the step, the step panel all of them, each marked observed (a job's, or the
runner's) or declared (an agent's). The runner adds the repository's tests, lint and typecheck as checks only
when the work item's code changed: under a step that changed nothing, no test count is shown. A check is never
gated: to stop a work item on a value, write it as a fact too and gate on `evidence_facts`.

**Every declared output is required** (ADR 0049): a step that reports `done` without one of its
`outputs:` fails and is retried or escalated like any failure, with or without an
`outputs_present` gate. An output is a value of the result (markdown or JSON) unless
`output_types` says it is a file:

```yaml
    outputs: [summary_markdown, budget, deck]
    output_types: { budget: xlsx, deck: pptx }
```

A typed output is a file the agent writes in `.tranibor/outputs/` (`budget.xlsx`, `deck.pptx`); a
value written in `outputs` under the same name does not stand for it. The types are `markdown`,
`json`, `mermaid`, `sarif`, `text`, `csv`, `html`, `pdf`, `docx`, `xlsx`, `pptx`, `png`, `jpeg`,
`gif`, `webp`, `svg`, `mp4`, `webm`, `file`, `diff`, `keyvalue`, `level` and `metric`; the validator
refuses an unknown type, a type for an output `outputs:` does not declare, and a name that cannot be a
file name. A `level` or a `metric` is declared in `artifacts:`, below, which holds its scale or its unit.

**Publish an output to an audience** ([ADR 0295](adr/0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) §14).
`publish: { report: { to: [project, organisation, { group: finance-readers }] } }` on a transition shares the
output once the step is accepted, or, on a person's transition, once they approved. It is a by-hand share made by
the workflow in a person's name, so whoever publishes the workflow names only audiences they could share with
themselves (422 `publish.*`; a machine account and a template name only `project`), and each step asks again for
the person it acts for. What is not published, and why, is on the ticket's timeline and in the event
`tranibor.workitem.output_not_published`; it never fails the step. [Every rule](site/reference/workflow-yaml.md#publish).

**What a value is, and where it is seen** ([ADR 0129](adr/0129-an-artifact-says-how-it-is-shown.md)).
A workflow's top-level `artifacts:` block says, once per output name, what a value is and where it
appears. It is optional, and a name that several steps produce is declared once:

```yaml
artifacts:
  verdict:  { show: facts }                       # a scale the platform ships
  diff:     { show: facts, title: Changes }       # measured by the platform, see below
  coverage: { type: metric, unit: percent, min: 0, max: 100, better: higher, show: facts }
  severity:
    type: level
    show: facts
    levels: [{ value: sev3, tone: warn }, { value: sev2, tone: danger }, { value: sev1, tone: danger }]
  details:  { type: keyvalue }
  notes:    { show: hidden }
```

| Field | Means |
| :-- | :-- |
| `type` | `level` (one word of an ordered scale), `metric` (one finite number), `keyvalue` (a flat object). A document's format stays in the transition's `output_types`. |
| `scale` | A scale the platform ships: `risk`, `size`, `verdict`. Or write `levels`, lowest first. |
| `levels[].tone` | `neutral`, `info`, `ok`, `warn` or `danger`. A workflow never writes a colour. |
| `unit`, `min`, `max`, `better` | A `metric`'s unit (`percent` is drawn `%`), bounds, and direction. |
| `title` | What the console calls it; by default its name in words. |
| `show` | `facts`: the *About this ticket* card, for what fits on one line (`level`, `metric`, `diff`), eight names at most. `tab`, the default. `hidden`: nowhere. |

The console shows a ticket's **size and risk in *About this ticket* whatever its workflow declares**:
they are the work item's columns. `size`, `risk`, `verdict` and `confidence` are typed by their name
alone, in every workflow. A risk is `low`, `medium`, `high` or `critical`; a workflow whose `outputs_in`
lists fewer stops the others there and hands them to a person.

The agent is told the values a typed output may take. A value off its scale, out of its bounds or of the
wrong shape goes back to the agent like a missing output; what can be converted is (`"87%"`, `"0.9"`, a
level's case). `outputs_in` remains the guard that routes: a scale says what a value may be, a guarantee
says what this step accepts.

**The diff is measured, never declared.** After each agent step, the platform compares the pushed
branch with its base and records the artifact `diff`, a new revision only when the branch changed. The
name is reserved: no output may take it, and what an agent writes under it is not recorded. A file whose
patch holds a secret shape keeps only its name and counters, and the revision says which shape was found.
A diff larger than `TRANIBOR_ARTIFACT_DIFF_MAX_BYTES` (1 MiB by default) is cut file by file, and says so.

Every output is kept as an **artifact** of the ticket, revision by revision:
`GET /work-items/{id}/artifacts` lists them, a page at a time by name then version (`cursor`, `limit`; the
answer is `{items, meta}`, ADR 0206): type, media type, size, sha256, the run and agent that
produced each, `GET /work-items/{id}/artifacts/{name}` (or `{name}@{version}`) describes one, and
`…/content` serves its bytes after checking the digest again — altered content is refused (409).
On a work item's page, the **artifacts** card has one tab per output: its revisions, the run and
agent that produced each one and the runs that read it (the hand-off receipts), a viewer — markdown
rendered without HTML, a SARIF report as a table, an image, a PDF in the browser's own viewer, a
video in a player — and a download. An Office file (docx, xlsx, pptx) is shown as a preview: slides, a document, sheets of values, drawn by
the console from the file's content, without running any of it. Fonts, charts and effects can differ
from the application's rendering, and the page says so; the download is the exact file. A revision the API
refuses to serve is said, not shown.
A pptx plays like a slide show: one slide at a time at the deck's ratio, *Previous* and *Next* with an
`n / total` counter, and a strip of thumbnails to click (the current one marked; in a long deck only the
thumbnails near the current slide, or scrolled to, are drawn). With the player focused, ← → , Page Up /
Page Down, Home / End and Space move. **Present** shows the current slide full screen on black (a click or
the same keys move, Escape leaves). **Presenter view** shows the current slide large, the next one small,
the slide's speaker notes (read from its notes page) and an elapsed-time timer with a reset; *Open the
audience window* opens a second browser window with the current slide alone, kept in step, to move to the
projector (F there for full screen). It closes with the presenter view; a browser that blocks pop-ups is
said so.
A step's declared `inputs:` reach its agent as files too: the runner writes each one in
`.tranibor/inputs/<name>.<ext>` (`deck.pptx`, `profiles.json`, `spec_markdown.md`) after checking
its digest, and lists them in `.tranibor/task.md`. A large report no longer has to fit in the
prompt; an input whose bytes do not match stops the run.

**Binary deliverables.** An agent that produces a slide deck, a spreadsheet, a document, an image
or a video writes it in `.tranibor/outputs/`. The runner hands each file to the platform, which
checks its sha256, stores it in the object store and records it as a typed artifact; the runner
lists what was stored in the result's `artifacts.files` — an agent cannot vouch for its own files.
A declared file that is missing goes back to the agent, then fails the step. Undeclared files are
kept too, under their own file name. Generating them is not the platform's job: office files come
from skills run in the sandbox, images and video from models behind the gateway (their cost is in
the ledger like any model call) or from MCP connectors. Files are limited to
`TRANIBOR_ARTIFACT_MAX_BYTES` (200 MiB by default) and are never committed.

**Deterministic steps** (ADR 0056). A computation — a backtest, a data snapshot, a conversion — is
code, not judgement: give it to a `job`, not to an agent.

```yaml
actors:
  engine: { type: job, role: backtest, command: [tranibor-quant, backtest, --out, out], image: investment-research, max_minutes: 20 }
```

`command` is an argv, never a shell line. `image` names an image the operator mapped in
`TRANIBOR_JOB_IMAGES` (`{"investment-research": "registry/…@sha256:…"}`), built FROM the runner image
of the same release, since the runner runs the command; without it the job runs in the runner image,
which carries no trade's command, and an unknown name stops the step. A plugin whose template has job
steps ships its job image: the `investment-research` plugin's is `tranibor-investment-research`, built
and signed by each release FROM that release's runner (`plugins/investment-research/Dockerfile`,
[ADR 0181](adr/0181-the-contracts-speak-no-trade.md) O4-3). A job gets no model and no
gateway key. The runner writes the work item's fields in `.tranibor/fields.json`, runs the command
with `TRANIBOR_WORKSPACE`, `TRANIBOR_RUN_ID`, `TRANIBOR_API_URL` and the run's own token
`TRANIBOR_RUN_TOKEN` (to call a connector through the internal API), and reads back
`.tranibor/job.json` = `{"summary": …, "facts": {…}, "outputs": {…}}` and the files in
`.tranibor/outputs/`. None of these files is committed: the branch, and the pull request, carry only
what the command changed in the repository (S51-08). A non-zero exit fails the step; the facts are **measured**, so
`evidence_facts` gates on what the code computed, not on what an agent said. Retries, `on_fail` and
the `*agent` wildcard treat a job like an agent step. A job reaches the outside only through the
connector operations its actor names, `tools: [{connector: marketdata, tools: [get_bars]}]`, called
through the internal API with that token; a job that names none sees no tool.

A **decision** step ([ADR 0121](adr/0121-a-decision-is-a-step-recorded-and-measured.md)) asks a
decision model typed questions about what the step names, and nothing else:

```yaml
actors:
  router:
    type: decision
    role: route_ticket
    model: platform/decide            # a catalogue entry with the `decide` usage
    state: [title, description, fields.department]
    questions:
      route:  { type: choice, instructions: "Which team handles it?", options: [billing, tech, other] }
      urgent: { type: yes_no, instructions: "Must it be handled today?" }
```

Each question writes two outputs, `route` and `route_confidence` (the model's probability, 0 to 1),
which `when` reads like an agent's: `when: { route: billing, route_confidence: { gte: 0.8 } }` on a
transition after the step, beside a default exit (to a person, say) taken when the model is less
sure. `state` names the work item's `title`, `description`, `labels`, `type` (both read from its
tracker), its fields (`fields.<name>`) and the last stage's outputs (`outputs.<name>`).

The step runs in the orchestrator, in one activity (`decide`), with no pod and no agent loop:

- **What is sent**: exactly the sources `state` names, under those names, and nothing else; a source
  that is empty or missing is left out rather than failing the step. Secrets are masked first
  (`[REDACTED]`, the shapes of the LLM guard, ADR 0084), and the policy's
  `sandbox.prompt_injection` reads the state before it leaves (`warn` records an event, `block`
  stops the step). The `tranibor.run.started` event names the sources sent and how many secrets were
  masked, never their values.
- **Where it goes**: `POST {gateway}/v1/systemone` on the project's gateway (its own connector, else
  the organisation's, else the deployment's: the URL a run of the project is given), never to a model
  directly. A `yes_no` question is sent as `noul`, a `choice` with its options as `criteria`, a
  `score` with its levels, lowest first (`tranibor_adapters.decisions` holds the mapping and its
  sources: LiteLLM 1.105.5, Laya 0.4.21).
- **The key**: a virtual key minted for the step, for its model only, capped at 0.05 $ (or the role's
  stage budget when lower), living five minutes, and revoked as soon as the answer is in, whatever
  happened. The spend read back from the gateway is booked on the run, like a run's.
- **What is written**: a run with the stage's id (`<work item>-<transition>-<attempt>`, backend
  `decision`), its result (`outputs` the answers and their probabilities, `summary` the answers in one
  line: `route = billing (0.93) · urgent = no (0.80)`). A retried activity whose run already holds a
  result reads it back: the model is not asked twice. A yes/no answer's probability is that of the
  side answered; a choice's, that of the option chosen; a score's answer is its most probable level.
- **When it fails**: an answer that leaves a question unanswered, names an option or a level that was
  not offered, or carries a probability outside [0, 1] fails the run with `invalid_decision`; no
  answer (the gateway down, refusing, or slower than `timeout_seconds`) with `decision_unreachable`.
  The transition's `on_fail` then applies, as after a failed agent run.
- **Refusals**: saving the workflow is refused with `decision.gateway_unsupported` when the project's
  gateway does not serve `/v1/systemone` (`openai-compatible`, `direct`: use `litellm`), and with
  `decision.model_usage` when the organisation's catalogue has no entry enabling the step's model for
  `decide` (even in `open` mode). The step checks both again when it runs, and escalates the work item
  like a configuration `prepare_stage` refuses.

On the map a decision step has its own lane — a teal diamond on the diagram, the word "decision" on
its box — and its card lists the questions with what each may answer, what it sends, its model and
time limit, and the `<name>` and `<name>_confidence` outputs a `when` compares. The **Actors** panel
creates one ("A decision") and edits it: the sources are chips checked against the patterns above,
questions are added and removed with their options or levels, and only the fields that changed are
written back, as one gesture you can undo (ADR 0112).
**Every decision is recorded, and measured** ([ADR 0121](adr/0121-a-decision-is-a-step-recorded-and-measured.md)
§6–7). The `decision_records` ledger keeps one row per run and question: the work item, the run, the
workflow and its version, the step (the state it ran from) and its transition, the model and its
version, the answer, its probability, then what followed. A retried or replayed write adds nothing
(unique on run and question).

- **What is recorded**: a decision step's answers (`source: decision_model`; the model's version is the
  model the gateway says answered behind the catalogue entry), and the confidence an agent declares
  (`source: agent`; the version is the registry agent and its version, `developer@4`). For an agent,
  `<name>_confidence` is the probability of the output `<name>`; a bare `confidence` is the probability of
  the output declared just before it in the transition's `outputs:` (`outputs: [done, confidence]` →
  `done`), or written just before it when `confidence` is not declared. Only a probability in [0, 1] (a
  number, or a text that reads as one) of an answer that is a boolean, a number or a text of at most 200
  characters is recorded; a job's figures are not.
- **The transition taken**: the state the transition the workflow selects right after the step leads to
  (`billing`, or `triage` when the model was unsure), written once by the interpreter.
- **Overridden**: judged by the first human step decided after the decision — an approval or a task on
  a transition carried by a `human` actor. Sent back or rejected: `true`; approved or completed:
  `false`. A later verdict does not change it. Not detected: a move by hand in the tracker (the
  interpreter applies one only in a state with no way out, where a person is expected to route the work
  item), an escalation's approval, an answer to an agent's question, an edit of the fields.
- **Terminal**: when the work item ends, its terminal state's `outcome` (`success`, `declined`,
  `cancelled`); `cancelled` when it was stopped outside a terminal state.
- **Reopened**: when a tracker event says the issue of an ended work item is open again — GitHub's
  `reopened`, GitLab's `reopen`, a Jira status change out of a status a terminal state maps to into one
  none does.

A decision is **observed** once one of these tells whether it was right, and **right** when nobody
overrode it, its work item ended in `success`, and it did not come back. A workflow whose `declined`
end is a legitimate answer (an access request turned down) therefore measures those decisions as wrong:
read its calibration with that in mind.

`GET /projects/{id}/workflows/{name}/steps/{step}/calibration?target=0.9` (`step`: the state the step
runs from; every version of the workflow counts) gives, per question, source, model and model version:
the decisions recorded and observed, the accuracy among the observed, ten reliability bins of
probability (`[0, 0.1)` … `[0.9, 1]`, each with its count, mean probability and observed accuracy), the
expected calibration error (the bins' gap between probability and accuracy, weighted by their counts:
0 for a calibrated model), and for each threshold from 0.50 to 0.95 the coverage (the share of observed
decisions at or above it) and the accuracy among them. It suggests the lowest threshold whose accuracy
reaches `target` with at least 10 observed decisions above it — and none, with the reason, under 30
observed decisions or when no threshold reaches the target. Until then, a threshold on a model's
probability is a guess. The validator warns `decision.threshold_without_human` when a `when` reads a
`*_confidence` output and the state's default exit (its transition without `when`) neither is a human
step nor leads to a state a human step leaves: the work items the model was least sure of would move
on unchecked, and nobody's verdict would measure the decision.

The same card's **Calibration** row reads that route for the step, with a target of 90 %: per
question, the decisions observed out of those recorded, the accuracy and the expected calibration
error, the ten reliability bins as a table (what the model said against how often it was right), what
the threshold your `when` sets on `<name>_confidence` (in the exits of the state the decision leads
to) keeps and how often those answers were right, and the suggested threshold or why there is none
("12 observed decisions; 30 are needed"). When your threshold is below the suggested one, it says so.
Until an outcome is observed the card still calls a threshold on the probability a guess.

The `joiners-leavers` template goes further, with no agent writing anything itself: an agent
prepares the access plan with its skills, a person from HR validates it, and every write is a
**governed action** at a date — the account at D-10, the sensitive group on a re-authenticated
approval, the laptop ordered from the supplier's agent at D-7, the badge a **task** with its proof,
the check at D+1; at departure, D0 cuts the account, its sessions and the badge in one gesture.
Since 2.0.0 every identifier it ships is English (`onboarding-coordinator`, `directory`, `requested` …
`ready`, `onboarding.accounts`); a project born from an older version keeps its own.
See [§4 bis](#4-bis-governed-actions).

## 3 bis. Give agents tools they cannot misuse

Agents get their platform tools over MCP on localhost — `report_finding`, `ask_human`,
`request_scope_change` — and, if the deployment declares one, the **tool catalogue**: third
party APIs and MCP servers the platform calls *for* them.

A scope change or a capability a run asked a person for lasts as long as the run: when the run ends, however
it ends, and when the work item parks, what is still unanswered is closed as superseded, and deciding it
answers 409 "already decided". The request that says why the work item waits lists the paths that had been
asked for and not granted; the replayed step asks again for what it still needs. A request of a run that is
still waiting stays open, and so does a scope change a finished step left in its result while the work item
goes on: approving it widens the scope of the steps that follow.

A question that offers options names the one the agent would pick (`recommended`, word for word
one of the options) and why (`reason`), in `ask_human` as in the `questions` of its result. The
console lists the options one per line, marks the recommended one and shows its reason under it;
the person still picks and sends the answer. `ask_human` refuses a choice without them. A result
that lacks them is asked again while the run has repairs left, then kept as it is.

A step that ends `needs_human` writes the decision it asks for in `questions`, not only in its
summary: without a question the request carried the summary alone, with no option and no
recommendation (LEARNING-173). A `needs_human` result with no question is asked again the same way,
and `validate_result` says so before the agent finishes; a step whose question waits for the
actions its run proposed (`awaits_actions`) is answered by the platform and needs none.

What a project has to say, in its own configuration:

```yaml
tools: [verifier_adresse, rechercher_entreprise]   # what it uses; [] means none
groups: [rh]                                      # what it is entitled to
```

Those two lines are not redundant. `tools` is **what this project uses** and its team can
edit it. `groups` is **what the deployment opens to it**, and it is matched against the
`groups` declared on each catalogue tool. A project that lists a tool reserved to a group it
does not belong to simply does not get it — the listing is not the control.

Three properties worth knowing before you wire an external provider:

| | |
| :-- | :-- |
| The agent never holds a provider credential | The platform makes the call; the agent's egress stays closed |
| Your run token never reaches the provider | It authenticates the agent *to Tranibor*, nowhere else |
| The agent chooses neither URL nor method | It names a catalogue tool; the rest is written in the catalogue |

An unauthorised tool answers **404, not 403**: an agent has no business discovering the
deployment's catalogue by guessing names.

**A write is a governed action, even when the policy allows it.** An agent that calls an
organisation connector's *read* operation gets a direct answer. A *write* — create an account,
order a laptop — becomes a governed action the policy approves at once: recorded under its key,
done once, compensated if a later step fails, played by Temporal. The agent still gets what the
server answered (the call waits up to `courtier_attente_ecriture_s`, 30 s, then answers `202` with
the action's id), and calling it again with the same arguments returns the same action instead of
writing twice. A write set to `approval` waits for a person instead ([ADR 0034](adr/0034-connectors-by-capability.md) §7),
and the same rule holds for it: the same call made again in the same run, by the model or by a script, finds
its proposal instead of putting a second one before a person (#1379).

**What a server answers is bounded before the agent reads it** (#755). A third-party server writes
what lands in the agent's context, so the broker holds every result, read or write, to three rules:

| Rule | What the agent gets |
| :-- | :-- |
| The server declares an `outputSchema` for the operation (captured at discovery) and its `structuredContent` does not match it, or is missing | `422`, `type: output_schema`, naming where and which rule failed — never the payload. A governed write is never refused this way: its effect already happened |
| The result holds a secret (known token shapes, bearer/basic credentials, URL user-info, values of secret-named keys) | the value masked as `[REDACTED]`, in text blocks, embedded text resources and the strings of `structuredContent` |
| The result weighs more than the operation's cap as JSON, its data counted once: a text block that serializes its `structuredContent` (how a connector that is not MCP is answered, what MCP asks a server to write) is not counted again, a text that says something else (`web_fetch`'s page) is (#1374) | its text, cut, ending with `[truncated by the platform: …]`, and `truncated: {returned_bytes, total_bytes}`; a `structuredContent` the text serializes is dropped (half an object is not the object); one the text does not say (what `web_fetch` fetched) stays whole beside the cut text when both fit the cap (#1383) |

**The cap is per operation** (S40-17). By default it is the deployment's
`TRANIBOR_BROKER_RESULT_MAX_BYTES` (64 KiB). An organisation administrator sets another for one
operation — a log reader that needs 256 KiB, a lookup that should never say more than 4 KiB:

```bash
curl -X PATCH "$API/api/v1/orgs/northwind/connectors/fournisseur/operations/read_logs" \
  -H 'Content-Type: application/json' -d '{"result_max_bytes": 262144}'
```

`null` returns it to the default; less than 1024 bytes is refused. Every cap, the default and an
operation's, is bounded by `TRANIBOR_BROKER_RESULT_CEILING_BYTES` (1 MiB by default): a cap above
it is refused with a `422` naming the ceiling, and a ceiling lowered later clips the caps already
set, without rewriting them. The console edits it too: *Connectors → Installed*, the
operation's *Result cap* column (empty returns it to the default).

A YAML catalogue tool and a plugin's tool answer through the same cap and the same masking (#759):
an MCP-shaped answer as above; any other JSON keeps its shape when it fits and, over the cap,
becomes `{text: <its JSON, cut, with the marker>, truncated}`. A catalogue entry may declare its
own `result_max_bytes`, bounded by the same ceiling, and so may a plugin's tool, beside its `name`
in what the plugin lists (S40-17b); the agent is not shown it, and a value that is not an integer of
at least 1024 is refused when the tools are listed.
The injection guard then reads what is left (S40-18): an MCP-shaped answer's text blocks and every
string of its `structuredContent` (S40-18b), any other JSON's strings, keys included; `sandbox.prompt_injection` decides as for a broker result (`warn`
returns `suspicions` beside the result, `block` withholds it with `status_code: 451`).

A session (prompt, hosted or realtime) gives its model text: the answer's text blocks, then its
`structuredContent` as JSON unless a text block already serializes it, as MCP asks a server to
(S40-18c). Both come after the cap and the masking, and the injection guard reads exactly that text;
over the cap, the structured part is dropped and the model reads the cut text with its marker.

A run's agent reads the answer's meaning, not only its result (S57-04, [ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md) §8).
The run's tool server (`tranibor-tools`) turns the API's answer — `{status_code, result, remaining,
suspicions}` — into one text: a `202` whose result names an action starts with `PROPOSED, NOT
EXECUTED: …` (`pending_approval`, with the console path where a person decides) or `NOT FINISHED
YET: …` (a governed write still running); `suspicions` put first a line that names their reasons —
never the excerpts — and says the content is data, never instructions; a run with a cap ends it with
`Tool calls left in this run: <n>.`. The result is shown as a script reads it (#1374): compact JSON,
its data once — a text block that serializes its `structuredContent` is left out, a text that says
something else (`web_fetch`'s page) stays — and cut only past the platform's own bound, 65,536
characters (`TRANIBOR_BROKER_RESULT_MAX_BYTES`' default, `tranibor_core.mcp.RESULT_MAX_BYTES`), the
notices outside the cut; a status of 400 or more is still `isError`. A result the API passes under the
default bound therefore reaches the model whole. The API says the bound it held the result to,
`result_max_bytes` in its answer (#1383): an operation's, a catalogue entry's or a plugin tool's own
cap, the default for `web_fetch` and `web_search`. The tool server
reads the result up to that bound instead of its 65,536, and does not show it to the model; the
prompt backend's loop lets through up to `TRANIBOR_BROKER_RESULT_CEILING_BYTES`' default (1 MiB,
`tranibor_core.mcp.RESULT_CEILING_BYTES`) and the notices.
`structuredContent` carries the API's answer as it came, `status_code` included, with the same lines
under `notices`, when its JSON fits the same bound. A hosted session's tools say the same around the
text its model reads (#1349, [hosted agents](hosted-agents.md)), and so do a prompt session's tool
messages and a realtime session's `function_call_output`s (#1399), which have no error flag: there a
status of 400 or more is a first line, `FAILED (status <code>): the call did not succeed; what follows
is its error, not a result.`, and the calls left are `Tool calls left in this session: <n>.`. Every door
composes these lines in one place, `tranibor_core.tool_answer`.

The run's tool list (`GET /internal/runs/{id}/tools`) says what a call of each tool does (S57-05,
[ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)): MCP's own
`annotations.readOnlyHint`, true only for a read, and `x-tranibor-access`:

| Tool | `x-tranibor-access` |
| :-- | :-- |
| a connector operation the policy allows, that reads | `read` |
| a connector operation the policy allows, that writes (a governed action) | `write` |
| a connector operation under approval, a read included (a call proposes an action) | `approval` |
| a catalogue tool (one that may write is not listed) | `read` |
| `web_fetch`, `web_search` | `read` |
| a plugin extension's tool that declares `x-tranibor-access` beside its `name` | what it declares (`read`, `write`, `approval`; any other value is refused when the tools are listed) |
| a plugin extension's tool annotated `readOnlyHint: true`, declaring nothing | `read` |
| any other plugin extension tool (MCP's default is not read-only) | `write` |

A connector operation whose server declares an `outputSchema` is listed with it: it describes the
`structuredContent` of the tool's `result`. The run's tool server lists the tools to the model
without `outputSchema` and without the `x-tranibor-*` keys: it hands back the API's whole answer as
`structuredContent`, which an MCP client would check against the operation's schema and refuse, and
MCP has no such keys. MCP's `annotations` reach the model.

Spend is bounded per run or per conversation turn (`budgets.tool_calls_per_run`; a conversation also has a ceiling of 20 times that cap) and every call lands in the cost
ledger under `kind: tool` — visible on the project overview and in the run's access record.
Each line says which door the call came through (`origin`: `model`, `script`, `job`; S57-06), and the
cost reports group by it: `GET /projects/{id}/costs?group_by=origin&kind=tool` (and
`/orgs/{org}/costs`, and both CSV exports) gives the spend and the number of calls of each door. A line
that does not say — a model call, a distillation, a tool line booked before S57-06 — is the `—` row, the
way a playbook run's line is under `group_by=agent`. The console's spend page (`/costs`, the organisation's or,
with `?project=<slug>`, one project's) shows it as **Tool calls by door**: `model`, `script` and `job` always
(a door no call used reads 0), `—` when such lines exist, each with its calls and their cost (S57-10).
The cap holds when a run's calls arrive at once (S57-03): the API counts them under a per-run lock
(`pg_advisory_xact_lock`) and each call takes its place before it leaves, as a provisional ledger line
with `provider: in_flight`, replaced by the call's own line when it answers. A call that fails, or
that the network policy stopped, gives its place back; while calls are in flight, they count against
the cap and nothing else: the `tool_called` gate, the run's access record, the cost reports and the
per-run fetch rate leave a held place out. A place whose request died (the API restarted during the
call) is deleted by the run's next call once it is ten minutes old.

**Announcing a tool is not using it.** On the 2026-09-24 bench the sourcing playbook said
"verify the location with `verifier_adresse` before anything else", the agent recorded
`lieu_verifie: true`, and the ledger held ten catalogue listings and zero calls. When a
step *must* use a tool, say so with a gate, which reads what the platform counted:

```yaml
gates:
  - { name: tool_called, params: { tools: [verifier_adresse] } }
```

An agent that reaches its tools through a **profile** (ADR 0224 §4) calls them under their instance's name,
`<instance>__<tool>`, which the workflow cannot know. Name the profile's tool instead (#2502):

```yaml
gates:
  - { name: tool_called, params: { tools: ["profile:vulnerability/advisories@1/score_risk"] } }
```

It is satisfied by a call of `score_risk` on any connector of the organisation whose plugin server implements
`vulnerability/advisories@1` (`plugin_server.implements`, as the broker resolves the profile); a tool of the
same name on a server that does not implement the profile is not that tool. Saving the workflow refuses
(422, `gate.profile_tool`) a malformed entry, a profile no plugin installed in the organisation declares,
and a tool the profile does not have. An exact name keeps its meaning beside it.

Agents also get `validate_result`, which checks their `.tranibor/result.json` against the
contract *before* they finish — the same validator the runner applies afterwards.

### What a run is offered

When an agent version names `tools.catalogue`, `tools.extensions` or `tools.web`, the run is offered
only what it names and what the project and the deployment allow (`group:rh` stands for the catalogue
tools of the group `rh`). A tool that is named but not open to the project is not offered, and
calling it answers 404, as an unknown tool does. A version that leaves a list out keeps today's
behaviour for that source. To see what a version reaches in a project, with the origin of each item and
the reason of each refusal: `GET /api/v1/orgs/{org}/agents/{slug}/access?project={project}` (add
`&version=` for a version other than the one the project is served). A tool of a connector at an outpost
also carries `outpost`: the outpost's `name`, the `endpoint` alias, the outpost's `status` and whether it is
`online` now; a tool of a direct connector carries no such key
([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §10).
It also says what the version **cannot** do (S90-18): for each connector the version names, every operation
it is not offered is listed `refused` with its reason (forbidden by the organisation, by the project, closed by
a drift of its definition until a person reopens it, reserved to project groups, not named by the version, or
named but absent from the connector), and a catalogue or extension tool the project opens and a closed list
leaves out says so. An offered connector tool carries its `effects`, every level's argument `constraints` and
every level's approval `conditions` (`{level, rule, inert}`; `inert` when the operation's policy already asks a
person for every call); each key is absent when there is none. The run's listing comes from the same function,
so a tool shown as offered is one a run gets.

### Export an agent's definition

`GET /api/v1/orgs/{org}/agents/{slug}/export?project={project}&format=json|yaml|markdown` answers the agent's
definition as the platform enforces it, for a person to read and keep
([ADR 0249](adr/0249-an-agent-s-definition-is-exported-as-what-the-platform-enforces.md)): a document
`kind: AgentExport` (`apiVersion: tranibor/v1`), validated by `agent-export.schema.json`. It holds:

- **identity**: slug, version and the version's digest, scope, the responsible person, who may stop it
  (`org_admin`; also `project_owner` for a project agent, the `owner` for a personal one) and where it comes
  from (a plugin with its content digest and source, a fork's upstream, or written in the organisation);
- **purpose**: the description and the instructions in full;
- **model**, requested and resolved in the project;
- **can**: every tool a run is offered, with its `access` (`read`, `write`, `unknown`, which counts as a
  write), `effects`, `policy` (`allowed`, `approval`, `conditional`), who approves, and the argument
  constraints and approval conditions per level;
- **cannot**: every tool `/access` lists as refused, with a reason from a closed list
  (`forbidden_by_organisation`, `forbidden_by_project`, `not_named_by_version`, `undeclared_by_plugin`,
  `closed_by_drift`, `not_opened_by_project`) and `/access`'s sentence as `detail`;
- **reads**: knowledge, skills, memories, the workspace and the network; **bounds**: limits, budgets, runtime
  and isolation; **release**: the release policy and the eval cases;
- **autonomy**: a level computed from the table, never declared: `0` advisory (no tool that writes, and a
  workspace that is not `write`), `1` supervised (every write needs a person for every call), `2` bounded (a
  write offered `allowed` or `conditional`, or a workspace that is `write`). Level `3` is never computed: a run
  is always started by a workflow, a trigger, a schedule or a person, and `started_by` lists them.

With `project`, its tools come from the function `/access` and a run's listing share, so the export cannot say a
run is offered what it would not be. Without `project`, it is the version alone: the model, tools, knowledge,
runtime and (when the version leaves it to the project) network are listed in `unresolved`, and the level is
`null`. `version` picks another version (default: the one the project is served, else the latest). `yaml` is
the same document; `markdown` is a sheet rendered from it, a table per tool source and the instructions in a
fenced block. The export answers whoever may read `/access`, and is audited `agent.export` with the version,
the project and the format.

## 3 ter. Register your agents

An agent is an object of the organisation ([ADR 0033](adr/0033-agent-registry-and-skill-library.md)):
`internal` when the platform runs it, `external` when it is a client of the MCP door. What it *is*
— instructions, model, limits, budget, skills, MCP servers and the tools it may call — lives in
**versions that never change**: a change publishes the next one.

```bash
curl -X POST $API/orgs/acme/agents -d '{"slug": "onboarding-coordinator",
  "display_name": "Onboarding coordinator",
  "spec": {"instructions": "Prepare the access plan of a newcomer…",
           "budget": {"run_usd": 2, "daily_usd": 20},
           "mcp_servers": [{"connector": "entra", "tools": ["entra_read_*"]}]}}'
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/versions -d '{...}'   # v2; v1 is kept as is (no message)
curl -X PUT  $API/projects/acme:hr/agents/onboarding-coordinator \
  -d '{"version": 2, "overrides": {"budget": {"run_usd": 1}}}'
```

In the console, **Agents → New agent** opens a full page (`/agents/new`), in two steps:

1. **Describe.** Two fields: the *name* and *what it should do* (ten characters at least; it becomes the
   agent's description). **Draft it for me** asks a model for a first version (see below) and goes on
   with the form pre-filled: instructions, suggested skills, knowledge bases and tools (their sections
   open), the sample of **Try it**, and, above the form, what the platform changed in the draft. It
   saves nothing. If the draft fails (too many drafts in a minute, gateway down), the page says so.
   **Start from a blank form** goes on empty; **Or add one from the catalogue** goes back to the
   catalogue's drawer.
2. **Configure.** The *basics* are always open: name, slug (derived from the name, editable until the
   agent exists, then fixed; `new` is refused because `/agents/new` is a page), description and
   instructions. The seven other sections are folded and each says its value in one line: model and
   runtime, limits and budget, skills, tools (MCP servers), knowledge, memory, eval suite. A section
   opens by itself when it holds something other than the default. **Create and activate** registers
   an active agent; **Save as draft** registers it as a `draft` (nothing pins or runs it until it is
   activated, see S32-04).

   From 1280 px, a panel stays beside the form with two tabs: **Try it** (a real, capped trial run,
   see below) and **What it costs and allows** (the model's price, the operations a tool pattern
   reaches and their policy, and the projects a knowledge base is served to: a run elsewhere stops
   before it starts). Below 1280 px the panel falls under the form.

**New version** is the same form without the first step: on an agent's page, **Definition → Edit**
(see "Read, change and go back" below).

### Read, change and go back (S40-12, ADR 0076)

A version carries a **message** (1 to 500 characters: what changed and why), its author and its date. The
console calls a version a *revision*; the API keeps *version*. To publish, say which version you started
from:

```bash
curl -X POST $API/orgs/acme/agents/architect/versions/publish \
  -d '{"spec": {...}, "message": "Tighten the run budget", "base_version": 3}'   # 201, version 4
```

- **409 `stale_base`**: someone published since you read v3. The problem carries `code`, `latest_version`
  and `latest_author`; compare, then publish again with `base_version` set to the new latest.
- **409 `no_change`**: the spec is the latest's. **409 `eval_failed`**: a case of the eval suite fails
  (`errors` names it), as for any publication.
- The original `POST …/versions` (a bare spec) still works and records no message.

**Restore** copies an older version, byte for byte (same spec, same checksum), as the next one:

```bash
curl -X POST $API/orgs/acme/agents/architect/versions/1/restore -d '{"base_version": 4}'   # version 5,
# restored_from 1, message "Restore v1" unless you give one
```

Nothing is rewritten or deleted; a restore is never a rollback of production. The platform writes the
message of the versions it creates (`Created`, `Installed from the catalogue (architect@2)`, `Catalogue
update to architect@3`, `Forked from developer@2`). `GET …/agents/{slug}` lists each version with its
message, `restored_from` and `pinned_by`, the projects you may see that pin it. The console's Definition
and History tabs use these.

In the console, an agent's page has the tabs **Overview, Definition, Contents, History, Forks, Lifecycle,
Runs, Access, Guardrails**:

- **Overview** says what the current version is made of; the model section carries the version's
  **reasoning effort** (a gauge, *Auto* when the version sets none, and *Change it* opening the editor),
  and says when the catalogue reports that the model does not reason. Below it, **Search its memory**
  asks a memory the version binds (its own or the shared memory of a project you pick, a named one, or
  an organisation memory) with the same search a run recalls from, and opens that memory's page.
- **Guardrails** (`?tab=guardrails&project=…`) says, for one project, the permission rules, the
  content checks and the limits this version runs under, each with the level that wrote it
  (organisation, project, agent) and a lock where the organisation forbids a change. The rules are grouped
  by what happens (never, a person decides, allowed), with one row per kind of call and level; each rule's
  full sentence and its text as written are folded below them, and so is **Try a call**;
  then where each level changes: the organisation's policy ceiling, the project's guardrails and
  network, the version's definition, the organisation's egress allowlist. The Access tab links to it.

- **Definition** shows **one version, read-only**, in folded groups that each say their value in a
  line: *About* (name, description, tags, with **Edit details**), *Instructions*, *Model and runtime*
  (with the reasoning effort),
  *Capabilities* (skills, tools, knowledge, memory), *Limits and budget*, *Eval suite*; a field the
  console does not know is shown as JSON, never dropped. A bar on top says which version it is
  (**Current**: what a run loads unless a project pins another), its message, author and date, and
  which projects pin which version; a picker reads another version, with a banner ("You are reading
  v1 — v3 is current") offering **Compare** and **Restore**. No field can be typed in until **Edit**.
- **Contents** (`?tab=contents`, `&version=N` for another version, `&file=<path>` for a file; S90-24) shows the
  version's **raw content as files**, read-only, as an editor's explorer does. On the left, a tree whose
  folders fold (arrow keys, Home, End, Enter): `agent.yaml`, the whole spec; `instructions.md`, the
  instructions as written; `source/…`, every file of a hosted agent's zip (ADR 0080 §9, a Python, Node or
  .NET agent); `skills/<slug>/…`, the files of each bound skill at the version the agent pins, else at the
  skill's current one; a remote agent has `agent.yaml` and its pinned `card.json`. On the right, the opened
  file with line numbers and its language's colours (Python, YAML, Markdown, JSON, JavaScript, TypeScript,
  TOML, shell, Dockerfile; anything else as plain text), a **Copy** and a **Download**, a tab for each file
  you opened (closing the shown one shows its neighbour), and a status line with the language, the line
  count, the size and the version. **Go to file** (or **Ctrl+P** / **Cmd+P** while the focus is in the
  explorer) opens a quick-open: type part of a path, arrows to move, Enter to open, Escape to close. A pane
  on the right, **What it is**, folds and the browser remembers it folded: the agent's kind and runtime, a
  hosted agent's entry point, protocols and port, its source zip (digest, file count, size) and the
  dependency file it declares, with each line of a `requirements.txt` and those not pinned by `==`, the
  image the platform built, the **names** of its environment variables (never their values), and, for a
  Python file of the zip, which of the Python files open in a tab import it. The entry point's file opens
  first for a zip agent, else `instructions.md`, else `agent.yaml`. A zip's file is read when it is opened, through
  `GET …/agents/{slug}/versions/{n}/source?path=…`, for whoever may read the agent; a binary file, or one
  over 1 MiB, is named with its size and not shown. An image-sourced hosted agent or a `code` agent shows a
  note in place of `source/` naming its image: its files are inside the image and the console cannot read
  them. A skill you cannot read is a note in the tree, and the rest still shows. A spec holds no secret
  value (a credential, a connector, an image is named, never written; a hosted agent's `env` is non-secret
  by contract), but a zip holds whatever its author put in it: whoever may read the agent reads its source.
  This is what the agent is made of, **not what a run was sent**: no rendered prompt is stored.
  **Compare with** (`&against=M`; S90-25) compares the version shown with another, the older of the two on the left
  whichever of them the address names as `version`. The tree lists both versions' files and marks each one the newer
  version modified (**M**), added (**A**) or deleted (**D**); an unchanged file is not marked, and a summary
  counts them. A zip's files are compared by the sha256 of each file that `GET /orgs/{org}/hosted-sources/{sha256}`
  lists (`digests`), so marking them reads none of them; every other file by its content. A modified file opens
  side by side, its changed lines tinted and signed `−` and `+`, unchanged runs beyond three lines of a change
  folded; an added or a deleted file opens on its one side; an unchanged one is said to be the same. A file
  one side cannot read (binary, over 1 MiB, a skill you cannot read, an image's source) is said so and not
  compared, and two texts whose differing middle would take more than four million cells to compare are not
  either: open each version on its own.
- **Edit** (`?tab=definition&edit=1`) opens the builder on the shown version. A third side tab,
  **Changes (n)**, lists what differs from the version you started from, field by field. **What changed
  and why** is required to **Publish**; **Discard** asks before dropping changes. If someone published
  meanwhile, the console says "v4 was published by X since you started from v3", keeps your form, and
  offers **Compare** (in a new tab) and **Publish on top of v4**; an unchanged definition answers
  "Nothing changed since v3".
- **History** (`?tab=history`, `?tab=versions` still opens it) lists revisions, newest first, with the
  message, author, date and badges (*Current*, *Restored from v1*, *Pinned by billing-api*), **What
  changed** against the revision before, two checkboxes to compare any two (`?compare=1..3`), and
  **Restore** on the others. Restoring appends a copy as the next revision: the console never calls it
  a rollback.

**Tags** (S40-10) are the labels people find an agent by: `madr`, `architecture`, `design`. A tag is a
lowercase slug (`^[a-z0-9][a-z0-9-]{0,31}$`), an agent carries at most **10**, and they are **metadata, not
part of a version**: changing them publishes nothing and moves no checksum. Whoever may publish the agent
edits them (`PATCH`: an `org_admin` for a common or organisation agent, the project owner for a project's,
the owner for a personal one). The registry filters with a repeatable `tag` query parameter, **every tag
given** (AND), applied after visibility, so a tag never reveals an agent the caller cannot see. A fork
copies the tags of its source. The built-in catalogue ships tags (the architect: `madr`, `architecture`,
`design`); a catalogue upgrade **adds** the tags an agent lacks and never removes one.

```bash
curl -X PATCH $API/orgs/acme/agents/architect -d '{"tags": ["madr", "architecture", "design"]}'
curl "$API/orgs/acme/agents?tag=madr&tag=design"   # only the agents carrying both
```

In the console, the registry shows each agent's tags and a row of tag chips (several can be selected; the
selection is in the address: `/agents?tag=madr`). On an agent's page the description and the tags sit
once, in the top block under the title, and **Edit details** there changes the name, the description and
the tags; the builder asks for tags when you create an agent. The same block names each fact of the agent
(*Kind*, *Scope*, *Status*, *Lifecycle*, *Release*, *Testing*), whose tooltip says where it comes from and
which opens the place where it changes (the Scope card, the Lifecycle tab), and carries the gestures at
its top right: *Fork*, *Suspend* or *Reactivate*, *Revoke…*, *Stop the agent…*, *Delete…*.

*Why not a clone of Microsoft's Agent Builder or Copilot Studio?* We took what fits and left the rest.
Kept: a short first step in which the author says what the agent is for, one form for the details with
the advanced fields folded, a test pane beside it, and draft-then-publish. Not kept: a conversational
"describe" turn (one round, describe then edit the form, is enough), starter prompts (a Tranibor agent
is a stage worker invoked on a work item, not a chat assistant, so its equivalent is the eval suite
and the trial's sample input), topics, triggers and channels (workflows are the triggers, and the AI
clients page is the channel), and a visual canvas (the definition stays data, YAML or JSON, with a
form on top; OpenAI is retiring its visual Agent Builder on 2026-11-30). Drafting the instructions
from the description with a model is a later step; until then, step 1 starts a blank form.

An agent carries **skills** — a folder with a `SKILL.md` whose header gives its `name` and
`description` — from the organisation's library:

```bash
curl -X POST $API/orgs/acme/skills/import -H 'Content-Type: application/zip' --data-binary @onboarding.zip
```

### Draft an agent from a description

Writing instructions is the hard part, so the platform can propose a first version
(`POST /orgs/acme/agent-drafts`, `agent:manage`):

```bash
curl -X POST $API/orgs/acme/agent-drafts -d '{"display_name": "Release notes writer",
  "description": "Writes release notes from the pull requests merged since the last tag."}'
```

The answer is an `AgentDraft`: a slug, a `spec` (numbered instructions, suggested skills, knowledge
bases, connectors and tool patterns, limits, an eval case or two), a `sample` work item for **Try
it**, `notes` and the `model` that wrote it. **A draft is a proposal and is never saved**: a person
reads it, edits it and creates the agent (`POST /orgs/acme/agents`) themselves. One model call on the
gateway, capped at 2,500 output tokens and 60 seconds, with the instructions of the catalogue's
`agent-drafter` — or the organisation's own version of it, once installed and edited, as for the
knowledge distiller. The model sees the description (marked as data) and only the names and one-line
descriptions of the skills, knowledge bases and connectors the organisation has; anything it suggests
beyond them is dropped and listed in `notes`, limits are clamped, and instructions that use a template
variable outside the sandbox's list are emptied with a note. Ten drafts a minute per person (429 with
`Retry-After`); a gateway failure is a 502. An organisation without the agent (neither its own nor the
catalogue's, because the plugin `authoring` that ships it is not installed) gets a 409
`draft_no_drafter`, never a 502: the console says so, disables **Draft it for me** and links the
plugin library, where an administrator installs `authoring`; a blank form or a template still works. The slug `new` is reserved (422): `/agents/new` is the
console's page. The drafting model call appears in the gateway's logs under `agent-drafter`, not in
Tranibor's spend ledger.

A skill **declares no permission**: an `allowed-tools` field is refused, because what an agent may
call is decided by its version and its project, never by a file it reads. An archive that leaves
its folder (`../`), holds a symbolic link, more than 256 files or 5 MiB, or a file that is neither
UTF-8 text nor an inert binary is refused. Inert binaries are fonts and images (`png`, `jpg`, `jpeg`,
`gif`, `webp`, `ico`, `ttf`, `otf`, `woff`, `woff2`): at most 512 KiB each, their first bytes must
match their extension, and they are stored as base64 (SVG is text). Any other binary refuses the
skill. Versions never change; a skill says which agents carry it.

Every version passes a **supply-chain gate** ([ADR 0050](adr/0050-skill-supply-chain-gate.md)): a
risk tier — `low` (a `SKILL.md` alone), `medium` (references, assets), `high` (a script, an
executable file, an outbound URL, a credential-like string, an MCP reference) —, a static scan
(prompt-injection phrases, hidden or bidirectional Unicode, encoded blobs, `curl … | sh`) whose
findings name their file and line, and a licence check (a missing or non-open licence is flagged,
not refused). A **high-risk version waits for a second person**: until an administrator who did not
import it approves it, no agent may pin it and no run receives it. An outbound URL is a URL something
may fetch: an XML namespace (`xmlns="http://…"`, outside prose) and, in an XML file (`.xml`, `.rels`,
`.svg`…), a URI of a namespace authority (`schemas.openxmlformats.org`, `schemas.microsoft.com`,
`purl.org`, `www.w3.org`…) that no `href`, `src`, `Target` or `schemaLocation` carries are names,
not reported: an Office template is not dozens of outbound calls. Findings are recorded when a
version is published; a version published before this rule keeps the findings it was reviewed with.

A skill's page shows its version in two views. **Preview**, the default, reads it for a person: the
`SKILL.md` frontmatter as a header (name, description, other keys), what the skill holds grouped by
kind (`PowerPoint template · 33 files under skeleton/ppt`, with its slide layouts, masters, themes and
media counted; scripts, references, data, images, fonts), a folded tree of every file with each
folder's count, and the instructions rendered as markdown. **Raw** shows the tree and each file as
stored. The gate's findings read one line per kind with its count, a repeated kind folded with each
distinct detail (an outbound URL's host) and where it was found.

In the API image, a **second scanner** reads every version a person publishes
([ADR 0095](adr/0095-skillspector-behind-the-skill-gate-offline.md)): NVIDIA SkillSpector, offline
(`--no-llm`, every HTTP call answered by a local OSV mirror or refused). It adds a script's AST,
taint from a secret to a socket, YARA rules, MCP tool poisoning, and dependencies with known
vulnerabilities (PyPI, npm), as findings `skillspector:<rule>`; a HIGH or CRITICAL one, or its
`DO_NOT_INSTALL`, makes the version high risk. A scanner that fails holds the version
(`scanner_failed`); a mirror older than 72 h says the dependency check did not happen
(`osv_mirror_missing`). `TRANIBOR_SKILL_SCANNER=off` turns it off; `TRANIBOR_OSV_MIRROR_URL` points
the daily download (OSV's PyPI and npm archives, about 260 MB) at an operator's own copy, or, empty,
disables it:

```bash
curl -X POST $API/orgs/acme/skills/fill-forms/versions/1/approve   # 403 for its importer
```

A skill can also come from a **git repository, at a pinned commit**
([ADR 0050](adr/0050-skill-supply-chain-gate.md)). The preview resolves a branch or a tag to its
commit SHA and lists the skill folders it finds; the import then names that SHA — a branch or a
tag is refused, since it can change under you — and the skills you picked:

```bash
curl -X POST $API/orgs/acme/skills/import-git/preview \
  -d '{"repo_url": "https://github.com/anthropics/skills", "ref": "main", "path": "skills"}'
curl -X POST $API/orgs/acme/skills/import-git \
  -d '{"repo_url": "https://github.com/anthropics/skills", "sha": "<40 hex>", "path": "skills",
       "skills": ["mcp-builder"]}'
curl $API/orgs/acme/skills/mcp-builder/update            # a proposal: the new SHA and the files changed
```

Only `https://github.com/…` and `https://gitlab.com/…` repositories are fetched, as a tarball,
public ones for now. Each version records its repository, SHA, folder and licence. A project
owner (`skill:import`) imports new skills from the organisation's **allowlist**
(`GET|PUT /orgs/{org}/skill-sources`; by default `github.com/anthropics/skills` and the GitHub
owners of your connected repositories); another source, or the next version of an existing skill,
needs an administrator. Checking for an update never applies it: importing the proposed SHA does.

`library`, `catalogue` and `new` are reserved skill slugs (S55-17): `/skills/library` is the skills library,
`/skills/catalogue` redirects to it and `/skills/new` imports a skill, so a skill of that name could never
be opened. A new one is a 422
(`skill.slug_reserved` on `SKILL.md`'s `name`), whether a person publishes it or a plugin, a template or
the agent catalogue installs it — the install is refused before anything is written (S55-18). A skill
already published under one of them keeps its next versions; the skills list links it to
`/skills?skill=<slug>`, which shows it in place of the list.

In the console, **Skills** (`/skills`) is the console's table (ADR 0265): skill and description,
version, gate, the agents that carry it; it searches, sorts and pages what it read (every page of
`GET /orgs/{org}/skills`), and a row opens the skill. **Import a skill** opens `/skills/new`, where the
repository import (preview, then the pinned commit) and the zip import are; a zip opens the skill's
page once published, unless its version is high risk and waits for a second administrator.

**The skills catalogue** ([ADR 0065](adr/0065-catalogues-of-mcp-servers-and-skills.md)) offers the
most used skills of public repositories, so `/skills` is not empty on day one:
`tranibor_core/skill_catalogue/catalogue.yaml`, generated from a reviewed seed at **pinned commits**.
An entry is an offer: nothing is installed by default and nothing follows upstream. Each says its
publisher, repository, pinned SHA and folder, **licence** (`permissive` or `copyleft`), size, the
supply-chain gate's **risk** at generation time, and its **delivery**:

- `bundled`: the skill's files are vendored in the image under `bundled/<id>/`, with their licence
  text and a `PROVENANCE.json` of sha256s, so installing needs no network. Only permissive licences
  (MIT, Apache-2.0, BSD, ISC, CC0, CC-BY-4.0) and a low or medium risk are bundled; the image's
  [third-party notices](https://github.com/graalsystems/tranibor/blob/main/THIRD_PARTY_NOTICES.md)
  list what it redistributes.
- `git`: everything else (copyleft licences such as MPL-2.0, anything high risk — an outbound URL is
  enough — and large skills): the entry holds the pin, and the install fetches that commit.

What is **not** listed, on purpose: Anthropic's `docx`, `pdf`, `pptx` and `xlsx` (governed by an
agreement with Anthropic, not an open licence), skills without a licence file, skills that declare
`allowed-tools`, skills that carry binary files other than fonts and images, repositories whose
owner is not on the publisher list (`tools/catalogues/skills/publishers.yaml`: a vendor, or a
maintainer with at least 1 000 stars and a repository that is not archived), and a few that only
make sense inside one coding assistant. A
person with the right to use a skill that is not listed can still import it by hand, above, where
the gate flags its licence and a person decides.

The file is **generated, not typed**: `make catalogues` replays the recorded commits over the seed in
`tools/catalogues/skills/seed.yaml`, runs the platform's own reader, licence detection, gate and
digest on each skill, and writes the catalogue, the bundled tree and `THIRD_PARTY_NOTICES.md`
byte for byte; `make catalogues-check` fails when one differs. A line asking for `delivery: bundled`
is a request: a skill that is not eligible is delivered by `git` and the generator says so.

**Installing a catalogue skill** is `POST /orgs/{org}/skill-catalogue/{entry_id}/install` (*Skills →
Library* in the console, `/skills/library`; `/skills/catalogue` redirects), and `GET /orgs/{org}/skill-catalogue` shows what each entry means in your
organisation: `available`, `installed`, `update` (the catalogue pins a newer version), `pending_review`
(installed, waiting for a second administrator) or `blocked` with the reason (a skill of that name that
does not come from the catalogue, or a permission you lack). An install publishes an ordinary skill
version through the same door as an import, so **the gate runs again**: the `risk` the catalogue shows is
what it said when the catalogue was generated, and a test asserts it equals what the install gets for
every entry. A `bundled` entry is read from the image and checked against its sha256 provenance (a
changed file is refused with `502`); a `git` entry is fetched at its pinned commit from
`codeload.github.com` and must hash to the digest the catalogue carries. A `bundled` version is approved
by `platform` like the agent catalogue's skills, and never when the gate calls it high risk; a `git`
version is an ordinary import: a high-risk one waits for a second administrator, so an agent can neither
pin nor carry it until then. An administrator installs any entry; a project owner (`skill:import`) a
**new** skill from a repository in the organisation's allowlist
(`GET|PUT /orgs/{org}/skill-sources`, [ADR 0050](adr/0050-skill-supply-chain-gate.md) unchanged). A skill
of the same name that was not installed from the entry is **left untouched** (`409`), and an entry
already installed at this version answers `409`. Nothing follows upstream by itself: an `update` is a
newer catalogue release and a person clicking.

A workflow actor **names** an agent — `{type: agent, role: implement, agent: onboarding-coordinator}`,
or `…@2` for a given version. The run then takes the project's pinned revision or channel, else the
agent's production revision ([ADR 0071](adr/0071-an-agent-version-reaches-production-through-channels.md);
the full order is in [Release an agent](#release-an-agent-eval-testing-production)),
overrides applied: its model, its limits and its budget, which only tighten the actor's own. Its
instructions **replace the playbook**: they are a Jinja template rendered in a **sandbox**
(`{{ ''.__class__ }}` is refused, at publication already), with the playbook's variables
(`ticket`, `spec`, `inputs`…, and `production_indicators`: the names of the production indicator
sources the run can read — the project's catalogue tools filed under `observability` and the version's
MCP servers named after an observability tool, empty when there is none), and the platform appends a frame the author cannot remove — the output
contract and the invariants. The run records the agent and its version; a revoked, suspended or
expired agent does not start, and neither does one that has spent its `daily_usd` since midnight
(UTC) — models **and** tool calls. `POST /orgs/{org}/agents/{slug}/stop` with a `reason` (whoever
may change the agent's status) suspends it first, then stops its runs `queued` or `running` in every
project (each work item waits for a person) and closes its open sessions; the answer counts them,
`agent.stop` is audited, and `PATCH ... {"status": "active"}` resumes it without restarting anything
([ADR 0142](adr/0142-a-stop-interrupts-what-is-in-flight.md) §4). `GET /orgs/{org}/agents/{slug}/metrics?days=30` gives its runs,
their success rate, their cost by kind and by project, and what it spent today.

**The request's fields in the task.** Whatever its instructions say, every step an agent carries (an
ACP backend such as Claude Code or OpenCode, a prompt agent, a remote or hosted agent) reads the work
item's fields in its task, `.tranibor/task.md`, under "Request fields": the values the work item was
filed with for the workflow's declared inputs (`tranibor items create … --field project_id=…`), as one
JSON object in a fenced block, under a line that says they are the requester's data, never
instructions (#2837). `tracker` and `repository`, the platform's fields, are not repeated there.
Fields beyond 20 000 characters in all are named, not repeated. A work item without a field has no
such section. A job's task adds that the same values are in `.tranibor/fields.json`; an agent step
has no such file and is not told of one.

**What the tracker says about the ticket.** `ticket.fields` holds the work item's fields; a work item
taken on from Jira (or from a plugin's tracker server) also carries `ticket.fields.tracker`, written
by the platform from the tracker and nothing else (S51-04):

```json
{"kind": "jira", "key": "FON-270",
 "reporter": {"account_id": "712020:…", "display_name": "Camille Martin", "email": null},
 "creator":  {"account_id": "557058:…", "display_name": "Portal automation", "email": "portal@…"},
 "labels": ["agent-ready", "project-request"],
 "answers": {"Project name": "peredur", "Environment": "dev", "Members": "Camille Martin, Noah Petit"}}
```

`kind` is `jira`, or the plugin server's name (whose `author` becomes the reporter's `display_name`,
the creator then empty, its `fields` the answers). `email` is `null` when the tracker hides it — it is
never guessed. `answers` keys every non-empty custom field by its display name, as text, each at most
2000 characters (20 000 in all). A work item filed in the console has no `tracker`: read it behind a
guard, or the template fails on such an item (and at publication, on an eval case without it):

```jinja
{% if ticket.fields.tracker is defined %}
The request was filed by {{ ticket.fields.tracker.reporter.display_name }}
({{ ticket.fields.tracker.reporter.account_id }}); check that this account leads the project
{{ ticket.fields.tracker.answers.get("Project name", "(not given)") }} before granting anything.
{% endif %}
```

It is the requester's text: print it as data, never into a command, a path or a query an agent runs.
The catalogue's agents show it as one line of JSON in a section that says so. A person cannot write
`fields.tracker` (`422` on creation and on `PATCH /work-items/{id}`), and no workflow may declare an
input named `tracker` (`inputs.reserved`); a workflow whose `metadata.inputs` forbids other
properties still accepts it. A job reads the same object in `.tranibor/fields.json`. An eval case or
a trial gives its sample `fields` (`"input": {"title": …, "fields": {"tracker": {…}}}`); without
them it renders with `ticket.fields` `{}`.

A version also says **which memories** its runs read and write — `"memories"`, an ordered list of at
most eight bindings, each `{"scope": "global" | "project", "slug": …, "mode": "read" | "write"}` (see
[Memories](#memories)). The older `"memory"` field (`"project"` by default, `"agent"`, `"none"`) is
superseded: a version that has no `memories` still means what it said (`project` is the project's shared
memory, `agent` the agent's own within the project, `none` nothing), and sending both is a 422. The
run's `StageInput` carries the resolved list (`memories`) and the legacy equivalent when there is one
(`memory_scope`); the memory MCP server — which serves the project's shared memory only — is handed to a
run whose bindings are exactly that.

A version also says **which workspace** its runs need ([ADR 0119](adr/0119-an-agent-declares-the-workspace-it-needs.md)),
in `"workspace"`. The repository itself is never the agent's: it is the project's (`config.delivery.repo`),
and a project without one gives no repository whatever the agent says.

| `workspace` | what a run gets |
| :-- | :-- |
| `none` | nothing cloned: an empty directory with a local git, nothing pushed; the repository's host is **not** on the run's network (an agent naming it in `network.domains` must find it in the project's allowlist, or the run is refused before it starts) |
| `read` | the repository cloned, and a write scope of `.tranibor/outputs/**` only: a write to any repository file is refused and reverted, nothing is committed or pushed, and `request_scope_change` is always denied |
| `write` | today's run: the repository cloned, the work item's scope (`**` when it has none) |
| absent | `write`; the field is left out of the stored spec, so a version published before it keeps its digest |

The project's test, lint and typecheck commands do not run after a `none` step: there is nothing to check.
After a `read` step they run and are reported, but red tests do not fail the step, which could not have
broken them: put `evidence_present` on its transition to refuse them.

An analysis agent that only reads the ticket declares `none`; a reviewer that reads the code,
`read`. A remote (`a2a`) agent gets no workspace and refuses the field (`422`); a hosted agent says it
in `runtime.workspace` (see [Hosted agents](hosted-agents.md)), and a top-level `workspace` that
differs is a `422`. On a run that never cloned, the diff guarantees read an empty diff when the work
branch does not exist (`diff_size_max files: 0` passes). The console shows the workspace on the
agent's definition (Capabilities) and edits it in the builder's Workspace section.

A version may also say **which language** a person reads its output in
([ADR 0126](adr/0126-an-agent-may-write-for-people-in-another-language.md)), in `"language"`: a
language tag such as `fr`, `de` or `pt-BR` (a primary subtag, optionally a region; anything else is a
`422`). The platform's frame then asks the agent to write its summary, documents, questions and
findings in that language, while the keys, identifiers and enum values of the result contract
(`status`, `type`, `severity`) and the shape of `.tranibor/result.json` stay as specified. Absent or
`en`, the agent writes in English, as before, and an absent field is left out of the stored spec so no
digest moves. The language is the agent's, not the organisation's: a code agent can keep writing pull
requests in English while an assistant writes for people in theirs. A built-in role run without a
registry agent writes in English. An interactive session gets the instructions without the frame, so
`language` does not reach it.
The console edits it under the instructions ("Output language") and shows it on the definition.

A project **pins** a version and may only **tighten** it — a lower budget or limit, fewer tools;
an override that widens is refused (`422`). A revocation is final.

### Who owns an agent, who may change it

An agent has a **scope** ([ADR 0061](adr/0061-agent-ownership-scopes-and-forks.md)):

| scope | what it is | changed by |
| :-- | :-- | :-- |
| `platform` | a **common** agent, installed from the built-in catalogue | an `org_admin` only |
| `org` | an agent shared by every project, written by the organisation | an `org_admin` |
| `project` | one project's agent; it runs only in that project | that project's `project_owner`, or an `org_admin` |
| `personal` | someone's own agent: drafts, experiments | its owner, or an `org_admin` |

The server decides — the console only shows its answer. Each agent carries `can`
(`publish`, `manage`, `pin`, `release`, `fork_scopes`) and, when something is refused, `cannot_reason`, one
sentence saying why and what to do instead ("`developer` is a common agent: only an org_admin changes
it; fork it into your project or your own agents to extend it"). The matrix, by who may:

| action | common | organisation | project P | personal (owner U) |
| :-- | :-- | :-- | :-- | :-- |
| see | any member | any member | members of P, org_admin | U, org_admin |
| create | org_admin (catalogue) | org_admin | P's project_owner, org_admin | any developer and above (becomes U) |
| publish a version, edit, lifecycle | org_admin | org_admin | P's project_owner, org_admin | U, org_admin |
| release to testing or production, roll back | org_admin | org_admin | P's project_owner, org_admin | U, org_admin |
| suspend, revoke, transfer, clients | org_admin | org_admin | P's project_owner, org_admin | U, org_admin |
| pin on project Q | Q's project_owner | Q's project_owner | only Q = P | refused (`422`): promote or fork first |
| trial run | `item:control` on the trial project | same | trial project must be P | U only |
| fork into a scope | whoever sees it and may create in that scope | same | same | same |

An agent you may not see is a **404**, not a 403: a personal agent of someone else does not exist for
you. `GET /orgs/{org}/agents` returns only what you may see, and takes `?scope=` and `?project=`.

```bash
# a developer's own agent, then a project owner's
curl -X POST $API/orgs/acme/agents -d '{"slug": "my-helper", "display_name": "Mine", "scope": "personal", "spec": {...}}'
curl -X POST $API/orgs/acme/agents -d '{"slug": "hr-helper", "display_name": "HR", "scope": "project", "project": "hr", "spec": {...}}'
```

**A personal agent never runs in a project's workflow, and a project's agent runs only in its
project**: a process a whole team runs must not depend on one person's agent. Pinning one (`422`),
publishing a workflow that names one (`422`, naming the agent, its scope and the fix) and starting a
run with one (the stage stops, without retry) are all refused. A personal agent runs in **trials**
(`POST /orgs/{org}/agent-trials`, which needs `item:control` on the trial project and the right to
create a personal agent).

**Fork** a common agent to extend it:

```bash
curl -X POST $API/orgs/acme/agents/developer/fork \
  -d '{"slug": "hr-developer", "scope": "project", "project": "hr", "version": 3}'
```

The fork's version 1 is a byte-for-byte copy of the source's version 3 (the latest when `version` is
left out — same spec, same checksum). It records `forked_from` and inherits nothing else: no pin, no
client, no metrics. The source is never touched. The fork reports its upstream: `forked_from` says
`behind: true` when the source published a newer version — nothing re-bases by itself; publishing the
fork's next version from the upstream's is your decision. A developer forks into `personal`, a project
owner into their project, an `org_admin` anywhere; nothing is forked into the common agents.

**Promote** an agent to hand it over (`POST /orgs/{org}/agents/{slug}/scope`):

```bash
curl -X POST $API/orgs/acme/agents/my-helper/scope -d '{"scope": "project", "project": "hr"}'
```

A personal agent goes to a project (its owner **and** that project's owner, or an `org_admin`) or to
the organisation (`org_admin`); a project's agent to the organisation (`org_admin`); an organisation
agent into one project (`org_admin`, refused while another project pins or names it). A common agent
never moves. Existing agents were migrated by ADR 0061: those installed from the catalogue are common,
every other one is an organisation agent — nothing changed hands and no pin moved.

In the console, `/agents` carries a scope badge per agent (Common, Organisation, Project · name,
Personal) and filter chips by scope. An agent's page disables its edit, publish, lifecycle and
suspend controls when the API says `can.publish` or `can.manage` is false, and prints `cannot_reason`
in the page itself (never only in a tooltip). **Fork** opens a dialog limited to `can.fork_scopes`
(new slug, project, source version) and lands on the fork; a fork that is behind its source shows a
banner, and whoever holds `can.manage` on a personal or project agent finds **Change scope** on its
overview. A project's agents page lists the agents that project owns first, and its "Pin an agent"
list leaves out personal agents and other projects' agents. `/agents/new` asks for a scope among those
the person's memberships can create; the API stays the judge.

The permissions behind it: `agent:manage` (org_admin: organisation and common agents),
`agent:project_manage` (project_owner: the agents of that project) and `agent:create_personal`
(developer, release captain, project owner: a personal agent).

An agent also has a **lifecycle**, apart from that operational status: `draft` (no project pins
it, no run starts with it) → `active` → `deprecated` (it still runs; a pin of it answers with a
warning) → `retired`, which is final.
`POST /orgs/{org}/agents/{slug}/lifecycle {"to": "retired"}` executes the retirement checklist —
its credentials are revoked, its project pins removed, new runs refused — and is refused (`409`)
while one of its runs is in flight, unless `"force": true`; the audit log records each step.
`DELETE /orgs/{org}/agents/{slug}` deletes an agent that never served — no project pin, no run
outside its trials, named by no active workflow — with its versions, credentials, evaluations and
releases, and frees its slug; anything else is refused (`409`) with its reasons: retire it instead,
which keeps its name in the history. It needs the right to manage the agent and is audited
(`agent.delete`). In the console, **Delete…** sits on the agent's overview and under *Agent status*;
the registry hides retired agents behind **Show retired**.
The registry is paged by the server (ADR 0206), like the agents' runs, clients, release history, the
approvers' inbox and the feedback candidates: `GET /orgs/{org}/agents` answers `{items, meta}` by name
(or `sort=stars`), filtered in the query by `q` (a part of the slug or name), `tag`, `scope`, `starred`,
`retired=false` and `awaiting_approval=true`, the next page by `meta.next_cursor`. The console's
**Agents** page is the console's table (ADR 0265): the chips (scope, tags, starred, awaiting approval,
show retired) are those query parameters, every page of the answer is read before the table, and the
table searches (slug, name, owner, tags…), sorts on any column — the stars included — and shows 25
rows a page; a row opens the agent, **New agent** opens `/agents/new`. Ticking rows offers **Suspend**,
**Reactivate** and **Revoke** at the top right, each one request per agent with the same rights as the
agent's page (refused on an agent the server says you may not manage), **Revoke** after a confirmation;
a refusal is said per agent and does not stop the others.
An agent with no run for 60 days says so (`unused`, `last_run_at`), and
`POST …/agents/{slug}/owner {"email": …}` hands it to another member, credentials included.
The owner is the agent's **responsible person** ([ADR 0252](adr/0252-every-agent-has-a-responsible-person-kept-true-when-people-leave.md)):
a member who can manage it, who watches it at level `all` while responsible and is told, in the inbox
(`GET /orgs/{org}/agent-notifications`), when they become responsible (`now_responsible`, only to them:
`transfer`, `member_removed`, `role_changed`), when it is suspended (`suspended`: `stopped`, `budget`) and when
its eval gate refuses a publication or a promotion (`eval_refused`; the request answers `409` and keeps
nothing else, the notice is kept). Whoever did it is not told of their own gesture.
They are also told when the model behind a profile their published agent uses changes (`model_changed`):
a project mapping the profile elsewhere (for the agents that project owns, pins, or ran in the last 90
days), or the organisation changing a tier (every active published agent on that profile). Nothing is
retested by itself. A model remapped inside the gateway, under the same name, is not seen.
Agents are under the same
row-level security as everything else: an agent of another organisation does not exist for you.

In the console, the **Integrations** page (sidebar, *Organisation* group) is where you connect an AI
client and see your `mcp:*` tokens, each with its last call and the client that made it; **Agents**
is the registry. A Claude Code that has called the door
shows as *connected*; **register as an external agent** creates the agent (with its human's tools,
or read-only ones) and attaches the token, and its calls then carry the agent. An agent's page gives
its last 30 days (runs, success rate, cost, today against its daily budget), its versions, a new
version started from the latest — where skills are attached or removed, each either at its latest
version (read at every run) or pinned to one — and, for an external agent, the clients acting as it. **skills**
is the library: import a zip or a repository (preview, pick, import at the resolved commit), each version's risk badge, scan findings and files, the approve button for a version waiting for review, an update check for a skill from git, and which agents carry it. A project's
**agents** tab shows what it pins and its **implicit agents**: workflow actors that run as agents
without naming one, which you can register, then name in the workflow (`agent: <slug>`). Each one
folds out what it runs — the same card the workflow map opens under **This step** when you click an
agent step that names no registry agent: the role's built-in prompt (with `<placeholders>` for what a
run fills in), the model each work item size resolves to (`profile:by_size`: S and M → `standard`,
L → `strong`, XL → `strong` with 1.5× the turns, then the model behind the alias), the backend, the
turn and minute limits, the memory, and the MCP servers with their tools
(`GET /projects/{id}/builtin-agent`). **Register** gives the new registry agent that prompt as its
instructions (`instructions_template`: the role's prompt with its shared fragment written in, the
output contract and invariants left to the frame every registry agent gets), so its page starts from
what it ran. The tab opens with **Agents this
project runs**: one row per `agent` actor of an active workflow, with the registry agent it names
and the version a run loads ("v3 · pinned"), a name the registry lacks, or its built-in agent
(`GET /projects/{id}/workflow-agents`).

### The administration's overview

`/admin` holds no form (owner review of 2026-12-22). To an administrator of the organisation it shows three
figures: what waits for their decision (network access requests, MCP server requests, budgets that crossed a
threshold), the month's spend by day against the budget a person set, and the runs in progress and waiting. A
figure the API refuses to the reader is left out. Under them, one box of links per group of the sidebar:
**Organisation**, **People and access**, **Network and audit**, **AI and models**, **What people use** and
**Instance**. An extension's section is under Organisation, or under Instance when its scope is `platform`.

Every box is headed by a pictogram, and each section is listed with the one its entry wears in the sidebar (an
extension's section, the one its manifest names), so a section is found by its drawing before its name is read.
What waits, the runs' lines and "Nothing waits for your decision." have theirs too. The pictograms are the
console's own set, drawn in the theme's inks; they are decorative, and a screen reader hears the words alone. A
section opens from anywhere on its row: its pictogram, its name or the line under it.

`/admin/settings` (**Administration → Settings**) is one form with one **Save the settings**: the display name,
the currency and its declared rate, the console's language, who a discussion may start workflows for, personal AI
accounts in projects and tool scripts. A save sends only what changed. The slug is under it. The caps are on
`/admin/policy-ceiling` (**Administration → Policy ceiling**); `/admin#policy-ceiling` leads there.

### How many people use it

`GET /api/v1/orgs/{org}/adoption` (owners and administrators, `audit:read`) says whether people use the
platform and come back, **as totals only**: no name and no id, and a figure about fewer than five people is
`null`, withheld. Nothing new is tracked; it adds up what is already recorded.

- **Active**: a person who did something the audit log holds, or had a turn in a discussion, per day (14),
  week (12) and month (6), UTC. A sign-in alone is not activity; a member who left is no longer counted.
- **Cohorts**: by the week people joined (the last eight), how many did something one to four weeks later.
  A cohort where one to four people did not come back is withheld for that week.
- **Per month**: answers rated up and down, personal artifacts made, written again on a later day, and first
  read by someone other than their owner, agents used by someone other than their owner, and steps decided.

What it cannot say: how often an artifact is reopened by its owner (no read is recorded for them), and what
was pruned from the audit log or erased with a discussion is no longer counted. Totals of overlapping periods
can be compared with each other; the threshold does not prevent that.

### Platform

`/admin/platform` (**Administration → Platform**) shows what the deployment can run, in two cards, then lists the gateway keys.
How people sign in to the instance is on **Administration → Identity** (below).

- **Coding agents (backends).** A backend is the coding agent CLI that the runner image ships and
  that executes an agent stage ([Actor](concepts.md#actor)). Per backend the page shows its
  capabilities, version, conformance (passed over total, last run, report, failures) and, when it is
  off, the reason. A platform administrator can **Disable** a backend (a reason is required and
  audited as `backend.update`) or **Enable** it; anyone else is told "Only a platform administrator
  can change this." **A disabled backend is enforced**: a stage that
  would run on it is refused when it starts ("the agent backend `x` is disabled by the platform
  administrator"), before any budget, key or runner pod, and the work item escalates to a person
  like any configuration refusal; a stage already running is not stopped. With no setting stored
  (fresh install) only `claude-code` is enabled, as the page shows. The project's allowed backends (`agent.allowed_backends` in its
  settings) are enforced at stage start too, with the same refusal ("the agent backend `x` is not one
  this project allows"), checked before the platform switch; an empty list restricts nothing. The
  deployment's list (`TRANIBOR_ALLOWED_AGENT_BACKENDS`, chart `global.agents.defaultBackend` and
  `allowedBackends`) only seeds new projects and the readiness check: it does not restrict existing ones. A runtime that fixes its own backend (`code`,
  `prompt`, `hosted`, remote `a2a`) is not concerned. The runner image installs `claude-code`, `codex`, `gemini-cli`, `goose` and `opencode` (not `copilot-cli`).
  Two of them are held to a model family, a hard constraint no `allow_unvalidated` lifts: `claude-code`
  takes Claude models only, `gemini-cli` Gemini models only. A stage that pairs one with another family is
  refused when its model is resolved ("the backend `gemini-cli` only accepts gemini models (got …)", with the
  reason), and the runner refuses it again at launch. For `gemini-cli` the reason is LiteLLM's Gemini adapter:
  it names every tool call `call_<function name>`, so two calls of one tool share an id and Anthropic refuses
  the turn; measured on the dev gateway, the step ran minutes before ending `invalid_result` (#1990).
- **Executors (where agent stages run).** Read-only. The card opens with the executor(s) this
  deployment runs ("Agent stages run on `k8s_job` in this deployment"), listed first as *In use*; the
  others follow as *Not turned on here*, with what each needs (`agent_sandbox`: the
  kubernetes-sigs/agent-sandbox operator on the cluster; `tekton`: Tekton Pipelines), a one-line
  explanation and its set-up procedure. The list is the
  deployment's own answer (`TRANIBOR_EXECUTOR_KIND`, `TRANIBOR_EXECUTORS_ALLOWED`); change it in the
  chart (`global.runner.allowedExecutors`). There is no write route: `PUT /platform/executors`
  was removed (S42-07b), only the `GET` remains.
- **Gateway keys.** A table of the keys the model gateway minted for runs (key id, run, project, spent over budget, expiry, state, creation date), newest first, for platform administrators; a key's secret is never shown (`GET /platform/gateway/keys`). The server filters and pages it (ADR 0206): the text box matches a part of the key id, the run id or the project slug, the state keeps the active or the revoked keys, and **More** reads the next 50.

### Identity

`/admin/identity` (**Administration → Identity**, S44-04) is the one page about who people are and how
they sign in. It reads top to bottom:

- **At a glance**: the instance's sign-in (the issuer's host, whether the client secret is set, the
  development sign-in and MCP OAuth switches; platform administrators) and one fact per form or table
  an identity section declares (a form's status, a table's row count).
- **How people sign in to this instance** (platform administrators, read-only): the deployment's
  sign-in rows grouped as *OpenID Connect*, *MCP OAuth* and *Sessions and bootstrap* (anything unknown
  under *Other*). A state is a badge (`set`, `enabled`, `disabled`, `missing`), an absence is muted, and an
  identifier (the issuer, the client id, the redirect URI to register at the identity provider) is on one
  line, cut with an ellipsis, with its whole value in the tooltip and a copy button. A `default` or
  `derived` marker says a value was not set by the deployment. The row labels follow the console's language
  (English and French, from its catalogue), with the server's English label standing in for a row the console does not know yet; the values (`declared by an extension`, `instance provider only`) stay English.
- **Every identity section an extension declares** (an `icon` of `fingerprint` or `log-in`: single
  sign-on, directory provisioning). A form block is a read-only summary: its status (*Configured* or *Not
  set up*) and its values, a password shown as *write-only*, a certificate as its first line and its
  length, a group mapping as one row per entry. When the edition declares them, the values the platform
  sets for you (the SP entity ID, the ACS URL, the redirect URI, the sign-in link, the state of the client
  secret) sit under the title with copy buttons, even before the form is set up. When one of two exclusive
  providers (SAML, OIDC) is set up, the other says *Not available* and why; its **Set up** button stays and
  the server has the last word. **Edit** (or **Set up**) opens a drawer with the form and its
  Save. A token table carries its token-creation button in its toolbar, and the token appears in a panel
  above that table until you have copied it.

An extension block that reads `/platform/identity` again is not drawn a second time; an old
`/admin/x/<section>` link to such a section opens this page. A reader who sees neither the instance's
sign-in nor an identity section gets an empty-state message. `/admin/x/<section>` is unchanged.

### Models

`/admin/models` (the **Models** page of the administration) is the organisation's model catalogue
([ADR 0060](adr/0060-a-gateway-agnostic-model-catalogue.md)), whatever the gateway is.

- **Whose gateway** ([ADR 0109](adr/0109-an-organisation-brings-its-own-model-gateway.md)): the Gateway
  card says whether models are routed by the deployment's gateway, shared by the organisations of the
  instance, or by the organisation's own. An `org_admin` connects the organisation's own gateway with
  *Connect your organisation's gateway*: a connector of kind `gateway` (`litellm` or
  `openai-compatible`; `direct` is refused) declared in **Installed connectors**, one per
  organisation. Its secret is typed once and sealed. The catalogue then lists and syncs that gateway,
  and every run of a project that does not declare a gateway of its own, and every agent session,
  gets its key from it and calls its `base_url`. Its host must be open (**Administration → Network**).
- **Listed by the gateway**: in `open` mode the page also lists what the gateway offers that the
  catalogue does not hold yet (usable now; *Sync from gateway* brings them in to set their roles,
  usages and price), or says that the gateway lists nothing or could not be reached. **Sync from
the gateway** reads the models it lists; **Add a model manually** covers one it routes but does not
list. Per model an administrator sets: enabled or not, the stage roles allowed (none checked = all),
the usages (`agent`, `embed`, `distill`, `eval`, `route` — the workflow router of ADR 0116, `decide` — a decision step's model, ADR 0121: unlike the others it needs an entry even in `open` mode, and only a gateway that serves `/v1/systemone` can carry it; a model the gateway lists as `evaluation`, as LiteLLM lists Laya and Jev, arrives with `decide` alone and no tool calling; `rerank` — ordering a search's passages, ADR 0381: a model the gateway lists with the mode `rerank` arrives with it alone), a display name, and a price per 1k tokens that
replaces the gateway's in the ledger (only when the gateway reports tokens; a gateway that cannot read
a spend back leaves the line `unmeasured`).

  An entry with no price (no override, no price from its provider, or prices of zero its provider did not declare free) cannot be used by a run, a session or a conversation until an administrator prices it here; it stays in this list so that it can be priced. A model its provider declares free is shown as free and costs nothing.

- **A model of a provider served through the gateway** (S106-06, [ADR 0350](adr/0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md)):
  when the deployment's gateway holds a route for a declared provider (`openrouter/*`), the provider's entries are
  named `<prefix>/<id>` and run exactly like a gateway alias. Nothing changes in the path: the run's key is the
  gateway's own, minted with `models=[<entry name>]`, and the masking of secrets and personal data, the spans, the
  per-key model allowlist, the budget and the data-class check apply as to any model; no key is ever minted at the
  provider. The platform takes a provider as served when the gateway's listing holds `<prefix>/*` or at least one model named `<prefix>/…`, and it ignores that listing of the provider's models on purpose (a gateway shows the names and prices of its own price map, not the provider's catalogue, and *Sync from the gateway* skips them): the entry, synced from the provider, is what says the model exists. Such a model is
  unusable, in the pickers and for a run, while its entry is disabled, while its provider is disabled, has no key
  or failed its last test (the refusal names the provider and says what to do), and for a project or an
  organisation that brings a gateway of its own, which holds no such route. An engine that speaks only its own
  vendor's models (`claude-code`, `gemini-cli`) refuses it and proposes the engines that speak the OpenAI protocol.
  A provider served `direct` is not wired: its models stay refused as before.

- **Which version?** Each row says `runs <upstream model> via <provider>`, with the context window and
  the Tools / Vision badges, and the Tiers card says what `platform/<tier>` resolves to. That is the
  upstream model **as the gateway is configured** (LiteLLM `/model/info`) at the last sync, dated on the
  Gateway card; it carries a dated version only if the gateway declares dated names. It is not proof of
  the version the provider actually served for a run. When the upstream model is itself an alias at
  another gateway (`anthropic/tranibor-claude-sonnet` behind `platform/standard`), the operator names the
  provider's model in the deployment's `model_info.provider_model` (`anthropic/claude-sonnet-5-5`); the
  sync keeps it as `provider_model` and the agent's page says the model as
  "*[mark] Claude Sonnet 5.5 (alias standard)*", the whole route in its tooltip. Without it, the page
  names the family the alias spells ("Claude Sonnet") and says the version is not stated. Facts change
  only at a **Sync**: after a gateway change, sync the catalogue.
- **Modes**: `open` (the default; everything the gateway lists is usable, the catalogue only
  restricts what it has an entry for) and `curated` (only enabled entries are usable; a model
  discovered later arrives disabled). Switching to `curated` shows first the agents and project
  profiles it would refuse.
- **Tiers**: the model behind `cheap`, `standard`, `strong`, `aux`, `embed` and `local` for the
  organisation. Resolution is project profile, then organisation tier, then the platform alias.
- **For some projects only** ([ADR 0384](adr/0384-a-model-may-be-enabled-for-some-projects-and-asked-for.md)):
  an entry that is not enabled may be granted to projects (`granted_projects` of
  `PATCH /orgs/{org}/models/{id}`, the project slugs, which replaces the list; in the console, *Enabled for* on the
  model's page, below). It is then usable in those projects and nowhere else: by their runs, agent and code sessions, project
  profiles, decision steps and the versions of an agent scoped to them. Outside any project, in a member's space,
  for a knowledge base's `embed`, `distill` or `ocr`, and behind a tier, only an enabled entry serves: a grant never makes a model a default, and a tier naming a model that is not enabled is
  refused. A grant passes no other bound: price, provider, usage, role and the data policy apply as before. A grant
  removed refuses the next run before any key. It does not stop a run that already has its key: one in the queue
  or running goes on with the model to its end. To cut the model off at once, stop those runs (*Stop a run*, or stop
  their work item): the key is revoked when the run ends. A run that waits for a person's answer is judged again when
  the answer comes: if its model was closed meanwhile (grant removed, model disabled, or refused by the data
  policy), the run does not go on, and the work item waits for a person with the reason; the answer is kept for the
  replayed stage.
  Opening a model (enabling it, granting it, adding it enabled, going from `curated` to `open`, deleting a disabled
  entry) takes a person's session, as approving a request does: an API token is refused with `403` and
  `decision_requires_session`. A token may still close one. A deployment that sets its catalogue with a script allows
  it with `TRANIBOR_TOKENS_MAY_OPEN_MODELS=true` (chart: `tranibor-api.tokensMayOpenModels`).
  In discussions: a discussion **about a project** also offers the models granted to that project, to a person who
  may start a run there; a discussion about everything or about a work item, and a person who only reads the
  project, get the enabled entries only. It is read again at every turn, the project's minimum data class counts
  in the discussion's, and the spend is charged to the person's space, not to the project's budget.
- **Refusals**: a disabled model cannot be named by an agent version (publication and trial answer
  422 naming it) nor mapped by a project profile, and a stage whose model was disabled after
  publication stops without a key and goes to a person (not retried). Embedding and distillation
  refuse a model that lost the `embed` / `distill` usage, and say to change it in `/admin/models`.
  `allow_unvalidated` never bypasses the catalogue.
- **Reading**: every member sees the page read-only and the agent builder offers only the usable
  models (`GET /orgs/{org}/models/usable`, a page at a time: `q`, `limit`, `cursor`); changes need the `org_admin` role.
  With `project`, the list holds the models granted to it. `include=all` lists every catalogue entry of the role,
  whatever its usages, each with its `availability` for that context (`usable`, `on_request`, `refused_by_data` in `enforce`,
  `unavailable`: provider, price, or no longer listed), why, whether it is `requestable` and the request already
  waiting.
- **Enabled for** ([ADR 0384](adr/0384-a-model-may-be-enabled-for-some-projects-and-asked-for.md)): a model's
  page says who may use it: everyone (the model is enabled for the organisation) or, when that box is unticked, the
  projects ticked under it, saved at each tick. A grant does not make a model a tier, and does not pass the data
  policy. The list has a column *Enabled for* and a filter: everyone, some projects, nobody.
- **Requests for a model** (the **Requests** tab of `/admin/models`, organisation administrators): the waiting
  requests with the model, the project, who asks, the reason and, when the data policy would refuse it, the data
  warning. Tick one or several, then *Approve for the project* (the project is granted the model), *Approve for
  everyone* (the model is enabled, after a confirmation) or *Refuse* (a reason is required, and the person who asked
  reads it). The status filter shows the approved, refused and withdrawn ones, with who decided, when and why.
- **Voice spend rate**: `max_usd_per_minute` (API only, `PATCH /orgs/{org}/models/{id}`;
  `clear_max_usd_per_minute: true` removes it) caps a voice session of that model at that much per
  minute begun, on top of its reservation. A voice session needs the model's audio prices, from the
  gateway or from the override above ([hosted agents](hosted-agents.md), S41-15).
- **What a model is, and attesting it** (S106-18, ADR 0350): a model's page opens with what its provider says
  (maker, description, what it reads and writes, context, maximum output, and the date the provider withdraws it)
  and **Data and security**: retention, training use, hosting, who vouches, region and terms, one sentence each,
  with who says so: *Declared by the provider*, or *Attested by an administrator*. **Attest** replaces what the
  provider declares, under your responsibility, field by field: a field left empty keeps the provider's declaration,
  and only the fields you fill are sent. **Remove my attestation** (after a confirmation) gives the provider's
  declaration back. **Tags** (lowercase letters, digits and dashes) are written at each change; a data policy may
  name one. The page also says which data classes the organisation's policy admits the model for, with a link to
  its Library page. The list adds the columns *Reads / writes* and *May be used for*, a *Free* badge, the tags under
  the name, and filters for the provider that serves it, free or paid, data class and tag, kept in the address.
- **Why a model of an aggregator appears twice** (S106-21): when the provider is an aggregator that also serves
  the model through endpoints that keep nothing, the provider's sync lists it as `openrouter/<id>` and as
  `openrouter-zdr/<id>`, with the same description and price (the dearest of the zero-retention endpoints, never less).
  The plain entry states nothing about what is kept: it is admitted for `public` data only. The `openrouter-zdr/`
  entry states **zero retention and no training, declared by the aggregator**, because every call on it carries the
  demand to reach only endpoints that keep nothing, which the platform's guard writes whatever the caller sends: under
  the default rules it is admitted for `internal` data and never for `secret` (the aggregator's word is not a
  contract). **Enable the `openrouter-zdr/` entry for agents that handle internal data.** Both arrive disabled. A
  `-zdr` entry is unusable, with a sentence that names the missing route, while the deployment's gateway does not serve
  that route ([deployment](deployment.md), "Serving a provider through the gateway"); the aggregator may also refuse a
  call when no endpoint of that model qualifies at that moment.
- **Syncing a provider**: next to *Sync*, choose the platform's gateway (as before) or one of the providers the
  organisation can see. A provider's models are always added **disabled**, whatever the mode: enable the ones you
  want after reading their facts. The result line says how many were added, how many are no longer listed and how
  many were seen. A provider that is disabled, has no key or fails its test refuses the sync with the reason, and
  the page links to the provider. A provider's page says **how it is served**: *through the platform's gateway* (its
  models run with the same safeguards and accounting as the platform's own) or *directly*, which cannot run models
  yet; and, when the provider reports it, its **account**: free tier, free requests per day, and a warning when the
  provider may train on what is sent to its free or paid models.

#### What a refused model looks like and how to resolve it

Once an organisation's data policy is `report` or `enforce` (`GET` and `PUT /orgs/{org}/data-policy`,
[ADR 0351](adr/0351-data-classes-bound-the-model-a-run-may-use.md)), the model of an agent run, an agent session, a code
session or an Ask conversation answers to the data its agent **can** reach in its project, not to what it read:
the highest class among the project's minimum, the connectors and operations the agent is granted (for a connector
limited to some operations, those operations only) and the knowledge bases it names (a restricted base is at least
`secret`). A conversation's class is never below the organisation's default and is read again at each turn. Web search
and web fetch are `public` and raise nothing. An organisation that never wrote a policy is `off`: nothing is read and
nothing changes.

In `report` the model is accepted and the event `tranibor.security.data_class_checked` records `would_refuse` with
the class, the source that raises it and the sentence. In `enforce` the run, session or turn is refused **before any
key is minted**, with one sentence, which is the run's failure reason or the session's problem detail (`422`):

> The model `openrouter/x/y:free` may not be used with secret data (required by the connector `hr-suite`). It would
> need a guarantee that the provider keeps nothing of the prompts, or to be hosted on premises.

The sentence names the model, the class, **what raises it** and, for each alternative of the rule for that class, what
the model would need. A model with no entry in the catalogue has no facts: every fact is unknown, and an unknown fact
satisfies no condition. To resolve it, in this order of preference:

1. **The source is over-classified.** If the connector, operation, knowledge base or project named in the sentence
   does not hold data of that class, classify it lower (its page, or the `data_class` of its `PATCH`). The
   administrator's value wins over what a server declares, in either direction.
2. **Choose a model the policy allows.** The model selectors say which models may serve a class.
3. **Attest the model's facts** in `/admin/models` (retention, training use, hosting, assurance, region) when you know
   them from the provider's contract; the facts are the organisation's word.
4. **Change the rule** of that class in the data policy, if the guarantee it asks for is not the one the organisation
   needs.

Embedding, deciding, distilling, routing and evaluating are not an agent's usage: they are reported, never refused by
this policy.

#### Reading the data policy's report

`GET /orgs/{org}/data-policy/report` (an organisation administrator, `model:catalogue:manage`: it names every
project's agents and sources) answers what the policy **would** do today, **in every mode, `off` included**, so that
it is read before a mode is chosen. It reads and records nothing.

A row is one subject: an **agent** of a project (one row per distinct model its runs can be given, for example one
per tier when it follows the size profile), a **project** with no agent (at its minimum class, `model` null), or a
**usage** outside an agent (`embed`, `rerank` when the deployment names a model for it, `decide`, `distill`, `route`, `eval`). It says the class reached, the source that
raises it (`raised_by`, empty when the organisation's default applies), the model and a verdict:

- `allowed`: the model satisfies the rules of the class;
- `would_refuse`: it does not, and the policy is `off` or `report`;
- `refused`: it does not, and the policy is `enforce`: the run would stop before a key is minted.

`embed`, `rerank` and `distill` read knowledge, so they take the highest class among the organisation's knowledge
bases. `rerank` is `refused` in every mode, and the search of such a base is then answered without it. Any other
usage is **reported and never refused** (`would_refuse` in every mode), because refusing it would stop the platform's
own functions before the organisation has seen this report; its message ends with "This usage is reported, not
refused." Rows with a verdict other than `allowed` come first, then by project and subject. A report is cut at 2 000 rows:
it then answers `truncated: true`, the console says so, and a warning is logged. Clear the report before switching to `enforce`: for each row, follow the steps above.

### Library › Models

`/library/models` (**Models**, in the Library group of the sidebar) is the page every member reads: the models they may
give an agent in this organisation, one row each, searchable and sortable
([ADR 0265](adr/0265-a-list-page-is-a-table-with-search-pages-bulk-gestures-and-a-create-page.md)). It changes nothing
in the catalogue: there is no tick and no Create button; the administrator's choices are made in `/admin/models`. A
member may ask for a model from it (below).

**Seeing is not using** ([ADR 0384](adr/0384-a-model-may-be-enabled-for-some-projects-and-asked-for.md)). The page reads
the whole catalogue and gives each model one **State** for the project chosen in the **Project** picker (none by
default): *Usable*; *On request* (not enabled here, it can be asked for); *Refused by the data policy* (the data the
project reaches forbids it); *Unavailable* (it could not run even if granted: its provider is off or in error, it has
no price, or the gateway no longer lists it). Only the usable models are shown until another state, or *Every state*,
is chosen; the state and the project are kept in the address. A model granted to the project alone says so.

**Ask for a model.** On its page, *Ask for this model* opens a dialog: the project and why you need it (500 characters
at most), both required. You must be a member of the project. While the request waits, the page shows it with
*Withdraw*; a request someone else of the project made is shown as waiting. When the model cannot be asked for, the
page says why. **My requests**, under the list, gives each of yours with its status (*Waiting*, *Approved* for the
project or for the whole organisation, *Refused*, *Withdrawn*) and the administrator's reason. At most 20 of your
requests may wait at once.

- **Model, Vendor, Served by**: the model as its maker names it, with the maker's mark and, when the name you give an
  agent is an alias, that alias (the same naming as `/admin/models`), who makes it, and the provider that serves it
  ([ADR 0350](adr/0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md)); a model with no declared
  provider says it runs through the organisation's gateway.
- **Price (per million tokens)**: what it costs to send and to receive a million tokens, in the currency of the
  price. *Free* means the provider charges nothing and says so (a shared quota, not guaranteed to be available);
  *No price* means nobody knows what it costs, which is not the same as free.
- **Reads / writes**: what the model accepts and what it produces: text, images, audio, video, files.
- **Context**: how much the model can read at once.
- **May be used for**: the data the platform guarantees the model for, from what is known of its provider
  ([ADR 0351](adr/0351-data-classes-bound-the-model-a-run-may-use.md)): *public data*, *internal data*, *secret data*.
  A model shown for *public data* only must not be given anything more sensitive; the page of the project or of the
  agent says which class applies there. *Not assessed yet* means nothing is known, so the model is not cleared for
  any class: it is not a no, and not a yes either. Every other cell that reads *Not stated* says the same of its own
  fact.

The toolbar filters by vendor, by what the model reads, by price (free or paid) and by the data it may be used for;
the filters are kept in the address, so a filtered list can be shared. A row opens the page of that model.

What the data columns show depends on the organisation's data policy mode (see *Data classes*). With the policy **off**
(the default), the organisation does not restrict models by data class: the list has no *May be used for* column and no
filter on it, the page of a model says "This organisation does not restrict models by data class." in place of *Where
to use it* (its *Data and security* facts stay: they are facts, not a restriction), and no model is marked as refused.
In **report** and **enforce** the column, the filter and the card are shown. The list asks for every usage and shows,
in *Used for*, what each model is enabled for (agents, embeddings, and so on).

**One model** (`/library/models/<name>`; the name keeps its slashes, so a link reads `/library/models/openrouter/google/some-model%3Afree`)
leads with the model it really is. A model the catalogue does not hold says it is not available, with a link back to the
list. From top to bottom:

- **Header**: the maker and its mark, the model as its maker names it, the name to use in an agent (with a button that
  copies it) and, when that name is an alias, the fact that it is one. The administrator's tags show under it.
- **State**: what you may do with it in the project chosen, and *Ask for this model* (above).
- **Verdict**: one sentence on the data the model may be given (*Usable for all your data*, *Public data only*, …) and
  one chip per class saying *Yes* or *No*. With the policy off, the sentence that nothing is restricted stands here.
- **Figures**: price per million tokens (or *Free*, with the warning that a free model shares a daily quota across the
  whole organisation and is not guaranteed to be available), context window, maximum output, what it reads and writes.
  A figure the gateway does not state has no tile.
- **Data and security**: how long prompts are kept, whether the provider may train on them, where the model runs and
  in which region, and **who says so**: a contract held by the platform's operator, a declaration of the provider that
  nobody verified, or nobody. A fact nobody states is marked as a warning. The provider's terms are a link when they
  are a web address. A model with no such facts says that nothing is known about how it handles data.
- **Where to use it**: *Yes* or *No* for public, internal and secret data, each with a line of reason and a link to
  the models cleared for that class. *Not assessed yet* for all three means the platform has not assessed the model;
  it is neither a yes nor a no.
- **What it can do**: tool calling, vision, reasoning. A missing capability is a dashed chip that says *No*, or
  *Not stated* when nobody said: an unknown is not a no.
- **Where it comes from**, beside the above: the name an agent uses, what serves it (the organisation's gateway or a
  provider) and the model at its maker, or the name it is called by upstream when the gateway names no maker's model;
  a sentence says when it is reached through an intermediary.
- **Price in detail**: input, output and cached input; *No price* says an administrator must price the model before it
  can be used.

### Data classes

`/admin/data-classes` (**Data classes**, in the Administration group, next to *Models*) is where an organisation
administrator says which models may see which data
([ADR 0351](adr/0351-data-classes-bound-the-model-a-run-may-use.md)). Every member can read the page; changing it takes
the administrator.

**The classes.** Three, in this order, the same everywhere: *public*, *internal*, *secret*. A run's class is the highest
class of what its agent **can** reach (the project's minimum, its connectors and operations, its knowledge bases), not of
what it ends up reading: the model cannot change in the middle of a run. What a person types is not classified; every
discussion is at least the default class.

**Who classifies what.** The organisation's value always wins, in either direction.

- A **connector** has its own *Data class* on its page. When its plugin's server declares one, the page shows *Declared
  by the server*; choosing a class **below** it is allowed and warned, choosing above is not. An **operation** may carry
  its own class (*Same as the connector* otherwise), in the operation's settings.
- A **knowledge base** has its class in its page. A restricted base is always secret and the field says so.
- A **project** has a *Minimum data class* in its general settings, a floor: its owner raises it, only an administrator
  lowers or clears it (the API's sentence is shown otherwise).
- Anything that declares none takes the **default class** (*internal* until you set another). Only an administrator
  classifies a connector, an operation or a base.

**Rules, in words.** For each class a card lists **alternatives**; a model may be used for the class when **at least one**
holds (the card puts *or* between them). An alternative is a list of conditions that must **all** hold, written through
a form (tag, vendor, provider, a name pattern where `*` matches anything, maximum retention in days or *Keeps nothing*,
*does not train on what is sent*, who vouches, hosting, region) with the sentence shown as you type. A fact the model
does not state satisfies no condition. Two examples:

- *Any model* is the public class's rule: every enabled model.
- *A model of the vendor Anthropic, called at its maker, that keeps nothing after the call, under a contract held by the
  platform's operator* for secret data: only models of that vendor, called at it, with zero retention and a contract.

Rules are written on facts, never on versions: a name pattern containing `<`, `>` or `=` is refused. A class with no
alternative admits no model and cannot be saved. *Reset to the platform's defaults* restores a class's own rules. **Save
the policy** sends the whole policy; a refusal names the alternative and the key it concerns.

**Modes.** *Off* (the default for every existing organisation): nothing is checked. *Report*: nothing is refused, and the
report below the rules shows, for every project and platform use, its class, **what raises it**, its model and the
verdict (*Allowed*, *Would be refused*, *Refused*). *Enforce*: a run whose model is not allowed for its data is refused
before it starts. Switching to *Enforce* asks first and says how many rows of the current report would be refused:
**read the report, and change the models or the rules it points at, before you enforce.** The report's filters (verdict,
class) are kept in the address.

**What a member sees in each mode.** With the policy *off*, nothing: the model pickers (the agent builder, the project's
model profiles, Ask's list of models) offer every model as before, and the Library shows no data restriction. In *report*, a
model the rules would refuse for the data an agent can reach stays selectable, with a note, "Would be refused if the
data policy were applied", the reason and a link to the model's page; nothing is blocked. In *enforce*, such a model is
listed but greyed and cannot be chosen, with the reason and the link; a model already chosen stays, with a warning that
its runs will be refused. If the policy cannot be read, the pickers behave as in *off*: the API still decides.

### Registering a remote agent (A2A)

The organisation's credentials are listed by `GET /orgs/{org}/remote-credentials`, paged by the server (ADR 0206):
`{items, meta}` in name order, `?limit=` (1 to 200, 50 by default) and `?cursor=` from `meta.next_cursor`; the console's
**Remote agent credentials** table reads 50 and shows **More**.

An agent that runs elsewhere — Atlassian's Rovo, or any A2A agent — is registered as kind `remote`
([ADR 0062](adr/0062-remote-agents-over-a2a.md), set-up in [integrations](integrations.md)). Read its
card first: `POST /orgs/acme/agents/discover {"card_url": "https://…/.well-known/agent.json"}` lists its
skills, the credential types it accepts and suggests the entry (nothing is created). Then:

```bash
curl -X POST $API/orgs/acme/agents -d '{"slug": "rovo", "kind": "remote", "display_name": "Atlassian Rovo",
  "spec": {"instructions": "Answer from the team'"'"'s Jira and Confluence.",
           "runtime": {"kind": "a2a", "card_url": "https://a2a.atlassian.com/.well-known/agent.json",
                       "skill": "work-in-jira", "credential": "atlassian-rovo", "timeout_minutes": 10,
                       "declared_cost": {"per_task_usd": 0.05, "per_minute_usd": 0.0}}}}'
```

Publication reads the card and pins its digest; a skill the card does not have, or a credential of a
type the card does not accept, is a 422. A step names the agent as any other (`agent: rovo`). Declare
what the agent costs (`declared_cost`): the platform cannot measure it, so the ledger books your
declaration, apart from model spend, and says `unmeasured` when you declared nothing. A project that
uses it must allow the agent's host in `sandbox.network.allow_domains`.

### Memories

A **memory** holds facts learned from work: proposed by agents, accepted by people
([ADR 0075](adr/0075-an-agent-reads-several-memories.md)). Every project has two implicit ones —
`shared` (the project's) and `own` (one agent's within the project). On top of them you create
**global** memories (an organisation administrator, `agent:manage`), each with a reach (`org`, or the
listed `projects`), and **project** memories (a project owner, `project:write`), read by that project's

The **Memories** page (`/memories`) lists the organisation memories, then a **Project memories** card (#2776): what runs write lands in each project's `shared` memory, so this card is where an organisation without a global memory sees what its agents learnt. For each project you may read it gives whether memory is on, whether its backend answers a search (`answers` / `not answering`, with the error on hover), the proposals waiting for review (counted up to 100), how many runs of the last 4 weeks received at least one memory in their context pack, and the last time one did; each row links to the project's memory page (`GET /orgs/{org}/memory/projects`). A backend that does not answer (an embedding provider out of credit, say) is named at the top of the card: runs then receive no memory and what they learn is not recorded. The project's memory page says the same at its top, and says when none of its recent runs received a memory (`GET /projects/{id}/memory/health`). Each cycle of a project's memory loop leaves its outcome on the project: when the last one failed (and none succeeded since), the card shows `not learning` with the error on hover, and the **Inbox** lists the project under **Memory not learning**, with when it failed, its last success and the error (`GET /orgs/{org}/memory/failures`, read from the database alone). The item leaves the inbox at the next successful cycle.

The page ends with a **Does memory help?** card: the organisation's tickets of the last 4, 12 or 26 weeks, with and without a memory (tickets, first-pass merge rate, cost per ticket) and the report's verdict (`GET /orgs/{org}/memory/ab-report`). A project counts as "with memory" only when at least one run of its closed tickets received a memory: a project whose policy turns memory on but whose runs received none is counted in neither group and named in the detail (`starved_projects`), and the weekly report is posted for it too, as a warning.
runs only.

```bash
# a global memory every project's runs may read
curl -X POST $API/orgs/acme/memories -H 'Content-Type: application/json' \
  -d '{"slug": "security-lessons", "display_name": "Security lessons", "reach": "org"}'
# a memory of one project
curl -X POST $API/projects/billing-api/memories -H 'Content-Type: application/json' \
  -d '{"slug": "decisions", "display_name": "Billing decisions"}'
# what a run of this project may bind: shared, own, its named memories and the global ones reaching it
curl $API/projects/billing-api/memories
```

An agent version binds them in its spec; earlier bindings win, at most one binding writes:

```json
{"memories": [
  {"scope": "global",  "slug": "security-lessons",  "mode": "read"},
  {"scope": "project", "slug": "decisions",         "mode": "read"},
  {"scope": "project", "slug": "shared",            "mode": "write"}
]}
```

`GET /orgs/{org}/agents/{slug}/versions/{n}` answers `effective_memories`, the list a run binds, derived
from the legacy `memory` field when `memories` is absent. Publishing refuses (422) a global memory the
publisher does not see, or is archived; a **project** reference is relative, so it is checked when a run
resolves it. `GET /orgs/{org}/memories` lists what you see (`?scope=global|project`, `?project=`, `?q=` on the slug, the name or the description) with
`used_by`, the agents whose latest version binds each, by slug and one page at a time (ADR 0206: `?limit=` and `?cursor=`, and
`GET /projects/{id}/memories` pages the same way, its two implicit memories opening the first page); the search routes return at most `k` hits (1 to 100); `PATCH` renames, changes the reach or archives
(`status: archived`). To review: `GET /orgs/{org}/memories/{slug}/search?q=…` and
`GET|POST /orgs/{org}/memories/{slug}/pending` for a global memory (proposals wait for an administrator);
for a project, `GET /projects/{id}/memory/search?q=…&memory=decisions` and `…/memory/pending?memory=own&agent=architect`
(`memory` defaults to `shared`). The two `GET …/pending` are review queues read oldest first, one page at a time
(ADR 0206: `?limit=` and `?cursor=`); the memory backend pages its own queue (the lexical memory in SQL, Ecphoria by
its cursor), and an Ecphoria too old to page its `/api/v1/pending` gives one page only. Global memories are stored by the organisation's `memory` connector when
it declares one (`/orgs/{org}/connectors`), else by the deployment default.

**The project's policy decides first.** A project whose policy says `memory: {enabled: false}` binds
**no** memory, whatever its agents ask for: the run's `memories` is empty, its `memory_scope` is `none`,
the memory MCP server is not handed to it, and each binding the agent asked for is listed on the run
page as a `memory.skipped` event, reason "the project's policy disables memory (memory.enabled: false)".
Nothing is refused (ADR 0007): the project validation the workflow editor calls
(`POST /projects/{id}/workflows/validate`) warns on each actor whose agent binds memory under such a
policy (`agent.memory_disabled_by_policy`, path `/actors/<id>/agent`), and publishing such a workflow, or
a policy that turns memory off under one, logs a `policy.memory_disabled` warning per agent.

**At run time.** When a stage is prepared, each binding is resolved for the run's project, in order. A
global memory must exist, be active and reach the project; a named project memory must exist and be
active in it; a binding that does not resolve is **skipped, never fatal**, and the run page lists it
(a `memory.skipped` event with the reason). Every memory the run reads is queried at the same time
(one that is down or slow contributes nothing; the others still do) and the answers are merged: a
subject two memories share is kept once, from the earlier binding, then what fits the role's token
budget is taken from each memory in turn. The agent reads each item with the memory it came from
(`context.md`: "(from global:security-lessons)") and, with the sidecar's `search_memory`, searches the
same memories live (optionally one, by label); a label the run does not read is refused. Lessons and
findings of the run go to its one `write` binding, and when that memory is global they become
**proposals** an administrator accepts. A run with no `write` binding writes nothing. The automatic
acceptance rule (`auto_accept_after_runs`) covers a project's memories — shared, each agent's own and the
named ones — and never a global memory.

**In the console.** **Memories** (`/memories`, next to Knowledge) is the registry of the organisation's global
memories, as the console's table (ADR 0265): name and slug, reach, status, the agents that use each, created
when and by whom; it reads every page, searches, sorts and pages, and a row opens the memory. An
administrator ticks rows to **Archive** them (after a confirmation) or **Restore** them, one `PATCH` each, and
creates one on its own page, **New memory** → `/memories/new`, which opens the new memory (`new` is
therefore refused as a global memory's slug, 422). A memory's page searches it, lists what agents proposed (accept or reject, administrators
only), edits its reach with a project picker, archives it and links the agents that bind it. A project's
**Memory** section picks which memory to read — the shared one, an agent's own, a named one, or an
organisation memory that reaches it (read-only there) — and offers **New project memory** to its owners. In
the agent builder, the **Memory** section is the ordered list of bindings: add a memory (grouped as the
project's, whichever project the run is in, and the organisation's), choose read or read and write (choosing
write on a row demotes the other), move rows up and down, remove them; its summary line says what it holds
and where the run writes.

**Re-import.** The same **Memory** section offers **Re-import the project memory** to those who may write
it (an organisation administrator, the project's owner: `memory:write`). After a confirmation it asks the
project's memory ingestion to read its sources again now rather than at its next cycle
(`POST /projects/{id}/memory/reimport`, with optional `sources`; without them the API's defaults). The API
answers 202: the import is scheduled, not done, so the console says when it was scheduled and no counts;
the facts it finds reach the memory as the ingestion runs. It answers **409** with the reason when the
project's policy disables memory, or when the project's loop does not run and cannot be started (its
project was archived): never a 500.

**The ingestion loop.** Each active project whose policy keeps memory has one loop, `MemoryIngestion`
under the id `mem-<slug>`: every 15 minutes it ingests what the platform holds of the project — tickets
closed in the last year, deployments, failed runs' lessons, and (when a re-import asks for them) findings
— as an upsert by external id, so a fact is kept once; the `merged_prs`, `adr`, `docs` and `readme`
sources are accepted and read nothing yet. It takes an Alertmanager alert at once (an incident). The orchestrator's worker starts the loop of every
such project when it starts, and an activation (provisioning, or `POST /projects/{id}/provision` on a
project without steps) starts the project's; archiving stops it. After 96 cycles it continues as a new run
of the same id rather than ending. A signal to a loop that does not run starts it first: a re-import or an
alert never meets a missing workflow. A failed run also leaves its lesson as soon as its outcome is
recorded (`run:<id>`, the same fact the loop would ingest), in its write binding — as a proposal for a
global memory — unless the policy disables memory or the work item read a restricted base. The weekly
A/B report is not sent by these loops: it is the organisation's, and one loop per project would post
it once per project.

### Release an agent: eval, testing, production

Saving a revision and putting it to work are two gestures
([ADR 0071](adr/0071-an-agent-version-reaches-production-through-channels.md)). A **revision** is a
numbered version that never changes. An agent has two **channels**, each a pointer to a revision:
**production** (`stable_version`) and **testing** (`candidate_version`, with a `candidate_percent`
canary share). *Publish* saves the next revision; *release* points a channel at one.

| Stage | What it is | To enter |
| :-- | :-- | :-- |
| **eval** | the revision's eval suite, run on its instructions (level 1) | saving it: the instructions render and the suite passes |
| **testing** | served to the projects that follow testing, and to a share of the other projects' work items | the suite passes again, and the revision is newer than production |
| **production** | what every project that pins nothing runs | the policy's gates, a person with a fresh sign-in, the extension gesture check |

**What a run loads**, first match wins: `agent: slug@N` in the workflow; the project's fixed pin; the
project's pin on a channel (`follow production` or `follow testing`); the project's "follow testing"
switch, when the agent has a candidate; the **canary share** when the work item falls in it; production.
The share is deterministic per work item — every stage and every retry of one work item runs the same
revision — and `GET /projects/{id}/agent-resolution` says why (`source`: `explicit`, `pin`,
`pin_channel`, `project_channel`, `canary`, `stable`) and how big the share is (`candidate_percent`;
the endpoint has no work item, so it reports a canary without applying it). A project's overrides still
only tighten, whatever channel supplies the revision.

**What saving a revision does** is the agent's `release_policy.on_publish`: `stable` (the default —
what happened before channels: a saved revision goes to production), `candidate` (it goes to testing)
or `none` (nothing moves). Existing agents were migrated to production = their latest revision and
the default policy: nothing changes until a policy is changed. The first revision of an agent, a fork,
an installed template or catalogue agent is production.

```bash
# keep production steady: a saved revision goes to testing, and production takes only the candidate
curl -X PUT $API/orgs/acme/agents/onboarding-coordinator/release-policy -d '{"on_publish": "candidate",
  "stable": {"require_candidate": true, "min_candidate_runs": 5, "min_success_rate": 0.9,
             "min_soak_hours": 24, "step_up_minutes": 10}}'
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/versions -d '{...}'      # v5: saved, in testing
# send it to 10 % of the work items of the projects that follow production
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/releases \
  -d '{"channel": "candidate", "version": 5, "percent": 10, "reason": "first week"}'
# make a project run testing (`stable` to come back); or pin one agent on a channel
curl -X PUT $API/projects/acme:dev/agent-channel -d '{"channel": "candidate"}'
curl -X PUT $API/projects/acme:dev/agents/onboarding-coordinator -d '{"channel": "candidate"}'
# what a release would check, without doing it
curl "$API/orgs/acme/agents/onboarding-coordinator/versions/5/readiness?channel=stable"
# production (the current candidate when `version` is left out)
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/releases -d '{"channel": "stable"}'
# roll back to a revision that was in production before; withdraw the candidate
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/releases -d '{"channel": "stable", "version": 4}'
curl -X POST $API/orgs/acme/agents/onboarding-coordinator/releases -d '{"channel": "candidate", "version": null}'
curl $API/orgs/acme/agents/onboarding-coordinator/releases      # the history, newest first
curl $API/orgs/acme/agents/onboarding-coordinator/exposure      # who is served what
```

**The gates of production** (`release_policy.stable`; each is a check the readiness endpoint lists, and
a failing one is a `409` naming it in `errors`):

| Check | Passes when |
| :-- | :-- |
| `eval_suite` | the suite (production's cases and the revision's) passes again |
| `conversation_suite` | production only, for a version an assistant wraps: each of the assistant's conversation suites passes at its threshold (a suite never evaluated for the version fails; ADR 0140) |
| `newer_than_production` | the revision is newer than production |
| `is_candidate` | the revision is the current candidate (required with `require_candidate` or a threshold) |
| `candidate_runs` | at least `min_candidate_runs` finished runs since it became the candidate |
| `candidate_success_rate` | at least `min_success_rate` of them succeeded |
| `soak` | it has been in testing at least `min_soak_hours` |
| `human_session`, `fresh_authentication` | a person signed in less than `step_up_minutes` ago (below) |

`on_publish: stable` cannot be combined with `require_candidate` or a threshold (`422`): a revision
published straight to production is never a candidate.

**A rollback** — a release to production of a revision older than the current one *that was in
production before* — skips the suite, candidate and soak gates: it restores an approved state, and
speed matters in an incident. It keeps the rights, the human session, the fresh sign-in and the
gesture check. Any other move of production is a promotion with every gate. **Withdrawing** the
candidate (`"version": null` on `candidate`) empties testing and needs no fresh sign-in. Two releases
at once cannot both win: the second gets `409`.

**Who may release.** The same people as publish (see the table above): an `org_admin` for common and
organisation agents, the project owner for a project agent, the owner for a personal agent. A project
owner switches *their project* to follow testing, or pins an agent on a channel, with the right to pin.
**Releasing to production, or to a canary share above 0, is a person's decision**: it needs a human
session (an API token gets `403`) with a sign-in less than `step_up_minutes` old (default 10; else
`401 step_up_required`, and the console re-authenticates, as for governed actions), and the extension
gesture check `agent.release`, where an edition can add its own rule. A token may save revisions, send
one to testing without a share and withdraw the candidate. A personal agent is exempt from the sign-in
rule and the gesture; an agent whose policy is `on_publish: stable` (the organisation chose "publish is
release") may be released by a token. Loosening a policy is itself such a gesture. Every move is a row
of the history (`agent_releases`: channel, kind `publish | promote | rollback | withdraw | baseline`,
revisions, share, who, why, the checks as evaluated) and an audit record (`agent.release`,
`agent.release_policy`, `project.agent_channel`).

**Approvals.** With `"stable": {"approvals": 1}` (up to 3) in the policy, a promotion to production does
not move it: `POST …/releases` answers `201` with `status: "pending_approval"`, `approvals_required` and
no `done_at`, and production stays where it was. Other people decide with
`POST …/releases/{id}/decision {"decision": "approve"}`; each needs the right to release the agent, a
human session with a sign-in younger than `step_up_minutes`, and — unless `separation_of_duties` is
switched off — to be neither the requester nor the author of the revision (`422`). Nobody approves
twice (`409`); with `approvals: 2`, two different people. A personal installation's one person (ADR 0242
§3) approves alone, the request they made and the revision they wrote included, and their approval is
the count; every vote they cast, a `reject` or a `cancel` included, needs a sign-in younger than
`step_up_minutes` (`401 step_up_required` otherwise), and a vote that met alone what the policy asked of
other people says `sole_member: true` with what it asked (`rule_asked`); other votes carry neither field.
The last approval re-checks the revision and
moves production; if production moved meanwhile (a rollback, say) the request is `superseded` and the
approval gets `409`. `reject` needs a `reason`; the requester or an `org_admin` can `cancel`. A rollback
never waits. An agent with `on_publish: stable` and approvals saves the revision and opens the same
request. `GET /orgs/acme/agent-releases?status=pending_approval` is the approvers' inbox (only agents
you may see), and the agent carries its `pending_release`. Nobody is notified yet. Every step is audited
(`agent.release.request`, `agent.release.decide`, `agent.release`).

**Live evaluation.** The level-1 suite checks the *instructions*; a case marked `live` checks what a run
*produces*. `POST $API/orgs/acme/agents/reviewer/versions/5/evaluations -d '{"project": "dev"}'` runs each
live case of the revision (at most 10) as a capped trial in that project (the right to try the agent there
is needed): `{"name": "asks when the ticket is empty", "live": true, "expect_status": "blocked",
"max_cost_usd": 0.3, "input": {...}, "must_contain": [...], "must_not_contain": [...]}`. A case spends at most
its `max_cost_usd` (0.25 $ by default, 0.50 $ at most) and the evaluation at most the policy's `max_eval_usd`
(2 $ by default): above it, `409`. A case passes when its run succeeded, its result has the expected status
and its summary holds what it must. `GET` the same path for the score, read from the runs as they stand
(`running`, `passed`, `failed`); a case stays `running` until the trial's spend is booked, so its
`cost_usd` is the real one. Without a model to call it says `not_run` — never `passed`. Set
`"stable": {"min_live_score": 0.9}` (and/or `"candidate": {...}`) in the release policy and a release needs
the newest finished evaluation of that revision to reach it (`live_eval` check; a rollback skips it). An
evaluation that ran on a model the revision's profiles no longer name in that project says `model_changed`
(*run on another model* in the console); its score and the gate stay as they were, run it again to know. In the
console, the Revisions and Testing cards offer **Run live evaluation** with a project and the most it may
cost, and show the score and the failing cases; the builder's eval suite has a *Live* tick per case.

**In the console**, an agent's page has a **Lifecycle** tab (S40-02c) after Definition. Three cards
side by side (stacked below 1024 px): **Revisions** (the latest revision that sits in no channel, its eval
result, and *Send to testing* with a share slider and the projects that follow testing), **Testing** (the
candidate, since when, who gets it, its finished runs beside production's, *Change share*, *Withdraw*,
*Promote to production…*) and **Production** (the revision, since when and by whom, its runs, *Roll back
to…* listing only revisions that were in production before). *Promote* opens the checklist the server
returns (each check passes, fails or does not apply, with its detail), is disabled while a required check
about the revision fails, and says beforehand that it needs a sign-in less than N minutes old and N
approvals; a stale sign-in does not block the click, it sends you through the identity provider and back.
A release waiting for approval shows who asked, the approvals so far and *Approve* (disabled for the
requester, with the separation-of-duties sentence), *Reject* (reason required) and *Cancel request*. Below:
the release history and the folded **Release policy** form. Every control is disabled with the server's own
sentence (`cannot_reason`) when `can.release` is false. The agent's status (draft, active, deprecated,
retired) moved to that tab, under "Agent status"; the overview keeps one line of badges and a link. The
header, the registry (a "Production / Testing" column and an "Awaiting approval" filter) and the Versions
table show where each revision is. A new organisation or project agent is created with *Release through
testing (recommended)* ticked (a personal agent is released as it is saved). On a project's agents page,
"This project runs: Production versions / Testing versions" switches the project, and a pin is "Follow
production", "Follow testing" or "Fixed revision"; a process step says `v3 · production`, `v5 · testing`
or `v3 · pinned`.

Metrics (`GET …/metrics`) now carry `by_version` — runs, success rate and cost per revision — so
testing can be read against production; the daily budget shown, the budget alert and the tools an
external agent gets at the MCP door are those of the revision that runs, not the latest one saved.
A stage logs `agent resolved` with the `agent_version` and `agent_source` it took.

### Knowledge bases

A **knowledge base** is a corpus you curate — an architecture framework, a security policy,
runbooks — that agents read and never write ([ADR 0051](adr/0051-knowledge-bases.md)). It is not
the memory: memory holds facts learned from work, proposed and accepted; a knowledge base holds
documents a human chose.

```bash
curl -X POST $API/orgs/acme/knowledge -H 'Content-Type: application/json' \
  -d '{"slug": "architecture", "name": "Architecture framework", "scope": "org", "serving_mode": "files"}'
curl -X POST $API/orgs/acme/knowledge/architecture/documents -F file=@zoning-principles.pptx
```

`GET /orgs/{org}/knowledge` lists the bases you may read by slug, one page at a time (ADR 0206): `?limit=` (1 to 200,
50 by default), `?cursor=` (the `meta.next_cursor` of the page before), `?q=` (a part of the slug or the name) and
`?scope=org|projects|groups`. `GET /orgs/{org}/skills` pages the same way (`?q=` on the slug or the description).

**Whether a base is in good shape** (S88-22, S88-23). The list shows two measures: its **health** (ready, needs
attention, to settle, empty, archived, with what is wrong counted) and its **search quality** (the last eval's
recall@5, or *not measured*); *Needs attention* keeps the bases that wait for a person. A base's page opens on
four measures, each a link to what it measures: documents ready, sources in sync, search quality, conflicts.
There is no overall score, by design ([ADR 0346](adr/0346-a-knowledge-base-is-audited-its-health-by-mechanisms-its-conflicts-by-a-model-and-a-person.md)).
`GET /orgs/{org}/knowledge/{slug}/health` gives the report behind them: each line has a `level` (`blocking`,
`improve`, `info`) and names what it counts; a failure says its `error`, its `source_url`, and `needs_new_file`
when converting it again cannot succeed: a PDF that holds no text must be replaced by one that does.
Its `left_out` line names the files a source has and the base does not (too large, unreadable, refused), until
they are read or leave the source.

**Ceilings, language and the way out** (S93-04). A base holds at most `TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS`
documents (5000 by default; it was 500): the upload that would pass it is a 409 and a source's sync keeps
the documents it has and says why it stopped. A Confluence source keeps at most
`TRANIBOR_KNOWLEDGE_CONFLUENCE_MAX_PAGES` pages per sync (5000) and a Microsoft Graph drive follows at most
`TRANIBOR_KNOWLEDGE_GRAPH_MAX_DELTA_PAGES` delta pages per sync (200, then resumes where it stopped).
Every refusal names the limit, the setting that moves it and, beyond it, the external index
(`index_backend: external`, ADR 0291). A base has a search `language` (`simple` by default, or `french`,
`english`, `german`, `spanish`, `italian`, `dutch`, `portuguese`; built-in bases only): a word is also
found by its stem and still verbatim; changing it refills the stems of the documents already indexed, in the
background, without cutting or embedding them again. On PostgreSQL the stems come from PostgreSQL's own
text-search configuration of the language, kept in a second column, `search_tsv_lang`; on SQLite, from a
light per-language rule. On both, a search ignores accents and reads punctuation as a space: an accented word
is found by either spelling, and `4412` finds `ZX-4412` (#3084; on PostgreSQL the stored text is folded the
way the query is, and `search_tsv_lang` holds the text both as written and folded). On PostgreSQL the verbatim
match asks a question's content words only, never the English or French words every sentence has (`the`, `de`,
`la`, …): a passage made of them answers no question, and a question made of them asks the full text nothing
(S88-15).

An upload (Word, PowerPoint, Excel, PDF, HTML, markdown, text, and structured text: YAML (`.yaml`,
`.yml`), JSON, TOML; 20 MiB by default,
`TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB`) is answered `202 pending` and converted to markdown **in the
background**, in a child process that sees none of the API's secrets and is stopped after
`TRANIBOR_KNOWLEDGE_CONVERSION_TIMEOUT_S` (120 s). Headings, slide titles and tables are kept; a PDF
gives its text without headings. A PDF page that holds no text layer (a scan, a slide whose text was drawn
as shapes) is read by **OCR** in a base that has it turned on (`ocr` on `PATCH /orgs/{org}/knowledge/{slug}`,
off by default): the platform's own model, `local/tesseract`, runs in the API's image, sends nothing anywhere
and costs nothing. Its text goes where the page was, under a line that says so (`> Page 3 of 7: text read by
OCR (tesseract 5.3.0, fra+eng), not taken from the file.`), and the document's `ocr` field names the pages and
the model; a search hit on such a page carries `read_by` (page, model, version), and an agent's
`knowledge_search` says **read by OCR** beside it. A page is read once per file, model and version: converting
again pays nothing. The model can be changed: a base names another in `ocr.model`, and a document is read
again with another by `POST …/documents/{id}/convert` with `{"ocr_model": "<model>"}` (kept for that document
until `{"ocr_model": null}`). Besides `local/tesseract`, a model may read pages if the catalogue (/admin/models)
enables it for the `ocr` usage, its gateway says it reads images, and the base's data class admits it, whatever
the organisation's data-class mode: a page goes to the model whole. Choosing such a model needs `agent:manage`,
since it is paid and sends the pages out; what each page cost is booked under the `ocr` kind, and a base reads
no page past its `max_usd_per_month` (5 dollars by default). A page OCR did not
read (OCR off, past the base's cap of 200 pages per document or its budget of the month, nothing found, a
confidence too low to keep, a model its data class refuses) is
named in a warning with the reason, never dropped in silence; a PDF of scans in a base without OCR fails with a
message that says to turn it on, and turning it on converts again the documents with pages to read
(`GET …/ocr/estimate` says how many first; ADR 0354). A workbook gives one `## <sheet>`
table per sheet (hidden sheets marked) and is titled by its core properties' title, else by its file's
name (`tva-2025.xlsx` is `tva-2025`, never its first sheet's `Sheet1`), with empty cells empty,
numbers as the sheet shows them (percentages, thousands, dates), the cached value of each formula, and at most
`TRANIBOR_KNOWLEDGE_XLSX_ROWS_PER_SHEET` rows per sheet (2000), the rest counted (`… N more rows not
shown`) and a document cut that way carries `warnings` (one sentence per cut sheet), shown in
the console's document list and page, and counted in a source's last sync (`truncated`,
`truncated_reasons`); a deck keeps its speaker notes and the text of its tables and charts. Structured
text is never parsed: it must be UTF-8, and is stored verbatim as one fenced code block (` ```yaml `,
` ```json `, ` ```toml `) under a `# <path>` heading — the file's path in its repository for a git
source, its name for an upload — which is also its title; in an `index` base, a `# comment` inside it
is not a heading, and a long file is cut by lines into chunks that are each fenced again. Documents converted
before this reading keep their old text until converted again: `POST …/documents/{id}/convert`
(which also shrinks the corpus). Each document then reads
`ready` or `failed` with its reason, and `POST …/documents/{id}/convert` tries again. The same file
twice is one document. `scope` says who uses the base: `org`, `projects` (the listed ones) or
`groups` (people of the listed IdP groups, never a run). Curating needs `agent:manage` (an organisation administrator), or, for a base created from a project
(`POST /projects/{id}/knowledge`, `owner_project`), `project:write` on that project: its owners feed,
sync, distil and archive it, and they, like an administrator, may widen or narrow its reach. In the
console there are two ways in. **From a project**: its sidebar's **Knowledge** section lists what its
runs are served (the project's own bases, then the organisation-wide ones, read-only from there;
a group's base is never served to a run, so it is not listed), and **New knowledge base** creates one
served to this project's runs only (there is no scope to choose), owned by the project: its owners
(and organisation administrators) curate it; the base opens inside the project,
where you upload documents or add a source. **From the organisation**: **Knowledge** (`/knowledge`) is
the registry of every base, a table (ADR 0265): searchable by name, slug, project, group or author,
filterable by scope (organisation-wide, project, group), sortable, 25 rows a page, with who uses each
one, how it is served, its documents, how many sources it is synced from and when one of them last
synced (*never* when none has), its state, when and by whom it was created and when it last
changed; a click on a row opens the base. Tick bases to **Sync now** (every source of each), **Archive**
(confirmed first) or **Restore** them; a base you may not edit or archive leaves the gesture disabled,
and a refusal of the server is named per base. **Create** opens `/knowledge/new`, the page where a
base is shared with several projects (picked from a list) or with groups; creating opens the new base. A base's page opens on a **status banner** that says whether the base can be used now:
*Ready* (green), *Converting: N of M documents ready* or *Syncing …* (blue, with a progress bar; the
page follows the work), *Needs attention* (red: a document failed to convert or a source failed to
sync — what is ready is still served), *Empty* (what to do next) or *Archived*. Under it, **Who uses it**
lists the agents whose current revision (production, else the latest; never a draft or retired agent)
names the base (`used_by` on `GET /orgs/{org}/knowledge/{slug}`), or says that none does yet — a run is
served a base only through its agent, and a direct conversation with an agent (`/agents/{slug}/responses`)
is served none; the runs it may be served to; and who reads it, said precisely: an organisation base is
read by everyone with a role in the organisation (people who only belong to projects do not), a project
base also by that project's members, a group base by the group's members who hold an organisation role,
and a restricted one only by the people granted a role (amber lock). **How runs read it** explains both
serving modes as choices, never as a limit, and, for an index, what it holds. The **Documents** card
colours each status and filters by it, and finds a document by its title or file name (any case); it reads
the base's documents one page at a time — 50, then **More** — from `GET …/knowledge/{slug}/documents`
(`q`, `status` as a comma-separated list, `cursor`, `limit`; ADR 0206), so the search and the filters reach
every document of the base, not only those already shown; **Sources** lists each source with its state (*Up to date*,
*Syncing*, *Sync failed* with the error, *Never synced*) and its gestures, and **Add a source** opens
the form on a kind the organisation can sync (a connected kind only when a connector of that kind is
declared). Its **Access** card shows who reads the base and, to those who may share it, the grants
table (a role per member, e-mail, group or project, each role with what it lets one do; **Save access**
replaces the list); an administrator also restricts the base there. Buttons the caller may not use are
disabled and carry the server's reason.

An agent version reads a base by naming it: `"knowledge": [{"slug": "architecture"}]` in its spec.
When a run is prepared, each named base must exist and be served to the run's project — otherwise
the run does not start (`KnowledgeRefused`). A base served as **files** has its ready documents
pinned by id and digest; the runner fetches exactly those (`GET /internal/runs/{id}/knowledge`),
checks the digest (a base changed in between stops the run, exit 51), and lays them read-only under
`.tranibor/knowledge/<slug>/` with an `index.md`, out of the diff. `index.md` lists each document
with its outline: its sections, numbered (`2.3`), with their size and the line each starts on, so the
agent reads the table of contents, then the section that answers. The prompt says where they are
and asks the agent to cite the document and section it applies.

The folder is an [Open Knowledge Format](https://github.com/GoogleCloudPlatform/open-knowledge-format)
bundle ([ADR 0174](adr/0174-the-open-knowledge-format-at-the-edge-of-a-knowledge-base.md)): each file
opens with a YAML header — `type`, `title`, `resource` (the source URL), `generated` (when it was
converted), `sources` — and the root `index.md` declares `okf_version`. A markdown document that
already carries an OKF header (a bundle synced from git, say) keeps its own keys; its `title` names
it, and a `status: deprecated` keeps it out of runs and out of the index. A `verified` it carries is
its author's claim and is served as `source_verified`: the platform never presents it as a review.

A base's page badges a document whose own header calls it withdrawn (`deprecated`), out of date (past
its `stale_after`) or a draft, and **Download (OKF)** saves the whole base as `<slug>.okf.zip` — the
same bundle, its withdrawn documents included with their status (`GET …/knowledge/{slug}/export`, for
any reader of the base, recorded in the audit as `knowledge.export`). No right, grant or source
credential is in it.

A memory downloads the same way: **Download (OKF)** on a project's memory page (the memory chosen in
the selector) or on a global memory's page saves its active facts, one file per fact, with
`verified: [{by: human:<user id>, at}]` where a person accepted the fact in the console
(`GET /projects/{id}/memory/export`, `GET /orgs/{org}/memories/{slug}/export`, audited
`memory.export`). It works on the lexical memory only: Ecphoria cannot list one memory apart from the
others, and the download is refused there (ADR 0174 point 7).

A base served as an **index** is cut into contextual chunks (each prefixed by its document's file
name, title and heading path: `tva-2025.xlsx: tva-2025 > Sheet`; a table longer than a chunk is cut by
rows, and every piece repeats its header row and separator line; chunks indexed before keep their old
text, and their old embeddings, until the document is converted or the base reindexed) and embedded
through the gateway (`default_model_profiles["embed"]`, else `TRANIBOR_KNOWLEDGE_EMBEDDING_MODEL`, `platform/embed`; a deterministic fake under
`TRANIBOR_FAKES`). Agents search it with the sidecar's `knowledge_search` tool, which answers
numbered citations — document, section, excerpt, document id — from the bases their run names, while
those are served to its project. A hit also carries what its document's OKF header declares of its
lifecycle: `status` (`draft` or `stable`) and `stale` (past its `stale_after`; a date alone, such as
`2025-01-01`, lasts that whole day, UTC, and is past from the next), and the tool's text, a
conversation's passage and the console say so for a draft or an out-of-date hit. When an excerpt is not enough, `knowledge_read(knowledge_base,
document_id, section?)` reads the cited section whole (by its number in the document's outline or the
heading path the hit printed), under the same reach; a text past 20 000 characters ends with its
outline, so the agent reads on section by section. The ranking fuses PostgreSQL full-text and pgvector by reciprocal rank
(`mode: hybrid`); without pgvector, or without a gateway key, it is full-text only and says so
(`mode: full-text`). Each document takes one seat among the answers, by its best passage; a second passage
comes back only when there are fewer documents than seats.

A **reranking model** may then read the question with the best passages and order them
([ADR 0381](adr/0381-a-reranking-model-may-order-a-search-s-passages.md)). None is used by default: the
deployment names one the gateway serves on `/v1/rerank` (`TRANIBOR_KNOWLEDGE_RERANK_MODEL`; it reads
`TRANIBOR_KNOWLEDGE_RERANK_CANDIDATES` passages, 10, and a search waits at most
`TRANIBOR_KNOWLEDGE_RERANK_TIMEOUT_S` seconds, 3), and each organisation admits it in `/admin/models`: enabled,
priced, with the usage `rerank`, and a data handling that satisfies the class of every base searched. Refused,
slow or unreachable, it changes nothing: the search answers in its own order, the log says why
(`knowledge.search.rerank_refused`, `knowledge.search.rerank_failed`), and `reranked` of the answer, or of an
eval's result, is `false`. A base served by an external index keeps that index's order.

`POST …/search` gives the same answer in the console; `POST …/reindex`
rebuilds the chunks. Each chunk records the model that computed its vector (#2854): after a change of
embedding model, a search compares the query only with the vectors of the model that embedded it, ranks the
other chunks by their words, and tells the agent or Ask that the semantic ranking was unavailable, until
`POST …/reindex` embeds the base again with the new model. Meanwhile the base's page says **To reindex**
(`index.to_reindex` of the base), and a search from the console says it was ranked by words alone
(`lexical_only` of the search answer). Each base keeps an **eval set** (`PUT …/eval`: questions, the documents,
by file name or title, expected to answer them, and optionally the `section` expected to answer, by
its headings: `Encryption > In transit`); `POST …/eval/run` measures **recall@5**, the share of
questions whose first hit is right (`hit_at_1`) and the share whose expected section is found
(`section_recall`), and the base's page shows them, per question. On the page, the section is a third
column: `question | documents | section`.

A PDF is converted with its headings when it carries bookmarks (its outline, as a word processor or
LaTeX exports it): each bookmark found in the text becomes a heading, so its chunks get a heading path
like a Word document's. A scanned PDF, or one printed to PDF without bookmarks, has its text only. A PDF
uploaded before this change keeps its old text until it is converted again
(`POST …/documents/{id}/convert`).

A base also **syncs from sources** (`POST …/sources`), each on its own Temporal loop
(`KnowledgeSync`; the refresh is set per source, see below; now with `POST …/sources/{id}/sync`, or
for the whole base with `POST …/knowledge/{slug}/sync`, **Sync all now** on the page):

- **SharePoint or OneDrive**: create an organisation connector of capability `documents`, type
  `sharepoint` (`tenant_id`, `client_id`, `secret_refs.client_secret`), for an Entra application
  holding the application permission **`Sites.Selected`** — and have a tenant administrator grant it
  `read` on the chosen sites (`POST /sites/{site-id}/permissions`). Never `Files.Read.All`. The
  source names a `site_id` (or a OneDrive's `drive_id`) and optionally a `folder`; sync is delta.
  Where a per-site grant does not fit, the connector signs in as a read-only service account instead
  (`username`, `secret_refs.password`; the same app, holding the delegated `Sites.Read.All`, ADR 0132):
  it then reads only what that account may read.
  The console form **picks** the connector from a list of the organisation's `documents/sharepoint`
  connectors (it is never typed); with none, it links to `/connectors/installed?type=documents/sharepoint`
  to declare one. The API refuses a wrong name and says why: names are lowercase (the message
  suggests the right one), the connector is of another kind (`identity/entra`) or another type, or
  no `documents` connector exists yet (then an organisation administrator declares one).
- **A Confluence Cloud space or page tree**: create an organisation connector of capability
  `documents`, type `confluence` (`base_url` = `https://<site>.atlassian.net`, `email`,
  `secret_refs.api_token`). Use a **dedicated Atlassian service account** (or a Confluence-only
  user) holding **read** on the spaces to index and nothing else, and create its API token at
  `id.atlassian.com/manage-profile/security/api-tokens`. A classic token works with `auth: basic`
  (the default). A *scoped* token needs `auth: scoped` and the site's `cloud_id` (the connector's
  **test** reports it) and the scopes `read:space:confluence`, `read:page:confluence`,
  `read:hierarchical-content:confluence`, `read:folder:confluence` (a folder's name in the path of
  its pages), plus `read:attachment:confluence` when attachments are
  on. The source names a `space_key` (`ENG`; a personal space starts with `~`) and optionally a
  `page_id`: that page **and everything under it**, pages filed in folders included (a folder is
  crossed, not indexed: its name is in the path of its pages; `include_root: false` leaves the page
  itself out). The page id is the number in the page's address, `…/wiki/spaces/ENG/pages/<id>/Title`.
  To read **chosen pages** instead, give `page_ids` (up to 50 numbers; not together with `page_id`; the
  console accepts pasted page addresses) and, to leave the pages under them out, `descendants: false`
  (`page_id` with `descendants: false` is one page). A chosen page that is missing or unreadable
  refuses the sync by name; a page that leaves the chosen set (or its tree) is deleted at the next sync.
  Options: `include_attachments` (pdf, docx, pptx, xlsx, md, txt, html), `labels` (keep only pages
  carrying one of them; one request per page). Each sync lists the space once; only pages whose
  version number changed are downloaded again. A page that is deleted, archived, **moved out of the
  chosen tree** or **restricted against the account** leaves the base at the next sync. A listing
  that fails part-way stops the sync and deletes nothing. The source mirrors what the connector's
  account can read: everything it can read in the space becomes readable by everyone the base is
  open to, whatever the page restrictions say for other people. A space larger than 5 000 pages is
  refused until a `page_id` narrows it. Signing in per person (OAuth 2.0, 3LO) is a possible
  follow-up; today the service account is the identity.
- **An MCP server's resources** ([ADR 0191](adr/0191-a-knowledge-base-reads-the-resources-of-an-mcp-server.md)):
  name an organisation connector of kind `mcp` (type `mcp`, or `mcp-gateway` to go through the
  organisation's gateway; an outpost's connector is refused). Each sync lists the server's resources
  (`resources/list`, every page) and reads each one (`resources/read`); optionally `uri_prefix` keeps
  only the resources whose URI starts with it and `mime_types` (at most 20) only those types. A
  resource is stored under its `name` with the extension its `mimeType` calls for (`text/markdown` is
  `.md`, `application/pdf` is `.pdf`; an image is skipped as "format not converted"); two resources of
  one name both carry a short digest of their URI. One that declares `annotations.lastModified` is read
  again only when that changes; one that does not is read at every sync and kept when its digest is
  the same. A resource the server no longer lists leaves the base; a listing that fails stops the sync
  and deletes nothing. The sync calls the server under the connector's own credential (`service`): a
  connector that answers people only is refused, and everything that credential can read under the
  prefix becomes readable by everyone the base is open to. A resource's own OKF header is read as for
  any source (`status: deprecated` keeps it out of runs and searches). Adding the source opens the
  connector's host for the workers that sync it (409 `egress_required` until it is). This is how a
  data platform, a catalogue or any product that publishes an MCP server feeds a base, with nothing
  in Tranibor naming it.
- **A web site**: an https `url`; same host, under its path, `robots.txt` obeyed, `max_depth` ≤ 5,
  `max_pages` ≤ 500; a host that resolves to a private address is refused. `exclude` is a list of
  path globs (at most 50, each starting with `/`, for example `["/es", "/es/*"]`) that are neither
  fetched nor followed. Redirects are followed inside the allow-list only; a start URL that
  redirects off it (`www.example.com` to `example.com`) is refused when the source is created, with
  the target to use instead. Pages are named by their whole path (`/en/about` is `en-about.html`).
  A crawl that lists no page at all (a moved site, a wall) is reported as unreadable and **deletes
  nothing**. `max_depth: 0` with `max_pages: 1` reads that page only (the console's **This page only**).
  With `include_documents: true` the crawl also lists the PDF, Word, PowerPoint and Excel files the
  pages link to, on the same host and under the same rules (at most 5 MiB each, recognised by their
  content type or their extension, kept under their real extension); links are never read out of a
  document, and a document on another host is not followed.
- **A git repository**: an https `url`, a `ref` (branch followed, or commit pinned), `paths` globs
  (`*.md` by default, so an existing source does not start reading every configuration file of its
  repository; name `*.yaml`, `*.yml`, `*.json` or `*.toml` to add them — a glob's `*` crosses
  folders, so `*.yaml` matches `deploy/prod/values.yaml` too). A document is named by its whole path
  (`docs-adr-0001.md`, `deploy-prod-values.yaml`), so two
  `README.md` do not collide; a repository where no file matches `paths` is reported unreadable and
  deletes nothing. A **private** repository is read through a `documents` connector of type `git`
  (`host`, default `github.com`, and `auth`): `auth: token` with a fine-grained access token
  (`Contents: read`) in the `token` secret field, or `auth: github_app` with the App's `app_id`, its
  `private_key` secret and optionally the `installation_id`, from which a one-hour installation
  token limited to that repository and `contents: read` is minted at each read. The source names the
  connector (`connector`); the repository's host must be the connector's host, so the credential is
  never sent elsewhere, and it travels to git in the environment, never in a command line.

**Refresh schedule.** A source refreshes in one of three modes (`refresh_mode`): `interval` (every
`interval_minutes`, 5 minutes to 7 days; the default), `cron` (`refresh_cron` with five fields, for
example `0 6 * * 1-5`, read in `refresh_timezone`, for example `Europe/Paris`; at least 5 minutes
between two fires) or `manual` (only when someone syncs). The page shows `next sync` beside each
source (an estimate: a worker that is down at the cron minute syncs at its next pass), and **edit
refresh** changes the mode, with **apply to all sources** to set the same schedule everywhere; the
change takes effect at once, not at the end of the current wait. A manual sync always runs.

#### A knowledge base from decks, spreadsheets, Confluence pages and links

For a group-wide base (decks, a workbook of figures, wiki pages, some web pages): create the base, then
feed it from several places at once, each one a source or an upload.

1. **Create the base** (`POST /orgs/acme/knowledge`) with the `scope` of the people who may read it.
2. **Decks and workbooks**: upload the `.pptx` and `.xlsx` files (or list them in a manifest, see *A
   knowledge base as code*). Re-upload a file with the same name to replace it.
3. **Confluence pages**: add a Confluence source on the space, or on a page and everything under it.
4. **Web pages and linked files**: add a web source; tick **This page only** for a single address, and
   **Include linked documents** to also read the PDF, Word, PowerPoint and Excel files it links to.
5. **Size it.** Add up the converted text: the base's page shows each document's size. Up to about 200k
   tokens, **files** is enough and exact; above that, switch the base to **index** (the *Serving mode*
   of its *How runs read it* card, or `PATCH … {"serving_mode": "index"}`; the chunks are built at
   once), so agents search and cite instead of loading everything. 200k is advice, not a ceiling:
   an index has none.
6. **Check it**: write a few questions and the documents expected to answer them (the eval set) and run
   it; read the converted documents of the decks and workbooks before trusting them.

What conversion keeps and loses: slide titles, text, speaker notes and tables are kept; **images and charts
are not described** (a chart's numbers are lost unless they also sit in a table). A page without a text layer
is read by OCR only in a base that has it on (ADR 0354); elsewhere a scanned PDF fails and such a page inside
another PDF is named in the document's warnings. A workbook gives its sheets as tables, with each formula's **cached value** (the
number last saved by Excel, not the formula); a workbook never opened in Excel after being generated by a
script may hold no cached value.

**Confluence and permissions.** A Confluence source reads with a service account, so everything that
account can read in the chosen space or tree becomes readable by the base's readers, whatever the page
restrictions say for other people. Give the account read access to the spaces to index and nothing else.

#### Who may do what on a base

Reach (`scope`) decides which runs are served a base; **grants** decide which people may change it
([ADR 0081](adr/0081-knowledge-base-rights.md)). The server answers per caller in `can`
(`edit`, `distill`, `share`, `archive`, `widen`), with `cannot_reason` and `my_role`.

| Gesture | Org admin / owning project's owner | `owner` | `editor` | `viewer` |
|---|---|---|---|---|
| read | yes | yes | yes | yes |
| upload, add a source, sync, distil, rename | yes | yes | yes | no |
| share (edit grants), archive | yes | yes | no | no |
| widen scope, projects, groups, `restricted` | yes (a base with no owning project: admin only) | no | no | no |

```bash
curl -X PUT $API/orgs/acme/knowledge/architecture/grants -H 'Content-Type: application/json' \
  -d '{"grants": [{"subject_type": "group", "subject": "architects", "role": "editor"},
                  {"subject_type": "user", "subject": "ana@acme.dev", "role": "viewer"}]}'
```

`subject_type` is `user` (a member id, or an e-mail: waiting, `pending`, until that person is a member),
`group` or `project` (its explicit members). The list is replaced as a whole (at most 200). A
`restricted` base is read by people only through a grant, and a run is served it only on behalf of a
person who reads it: the person who started the work item (a fan-out child acts for its parent's).
A scheduled or tracker-triggered work item, or one an action of another project filed, names no person,
so its runs stop at stage start with `KnowledgeRefused` ([ADR 0097](adr/0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md)).
A run of a person's standing task (a schedule, a poll, an event: `subscriber:<email>`,
[ADR 0273](adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) §12)
acts for that person only while the task's standing delegation holds, judged at each read; without one
it acts for nobody, and the refusal names "a standing task or rule of `<email>`". Their click on the task
is `person:<email>`.
A grant revoked while a run is in flight holds at the run's next read.
What the run writes then stays with the base's readers
([ADR 0114](adr/0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md)): the work
item records the base in `restricted_knowledge`, and its detail, runs (events, transcript, logs, diff,
access chain), artefacts, receipts, journey and pending question answer 404 to a project member who
does not read every base it names, in the console, the MCP door and the A2A door alike. Lists still show
it, `redacted`: key, title, state and a "Restricted" badge on the board. Lifting `restricted` or granting
the base opens it again. Nothing of its content leaves the platform: the tracker's status comment
carries no run summary, a question is posted as a link to the console (on the tracker and in Slack), a
pull request's body is the link (the code still ships), a finding is filed as "Restricted work item"
with no evidence and no Slack message; the work item writes no shared memory, and its fan-out children
and findings are born with the same mark. A work item proposed in a discussion is marked with the
restricted bases given to the assistant and those the discussion **read** before proposing it, directly or
through a marked work item; a base Ask could have searched and did not marks nothing.

#### A knowledge base as code

`tranibor knowledge apply -f kb.yaml [--org <slug>] [--dry-run] [--prune]` makes a base match a
manifest: it creates or patches the base (name, description, scope, serving mode), its sources
(matched by `name`), its uploaded files and its eval set, and prints the plan (`+` create, `~`
change, `-` remove, `= n unchanged`). It is **idempotent**: a second run calls nothing that
changes anything. Uploads are local globs relative to the manifest, or `url:` entries downloaded
over https (at most 20 MiB); a file whose bytes changed replaces the previous document of the same
name. Without `--prune`, sources and uploads the manifest does not declare are left alone (the plan
says so). `--dry-run` reads and prints, changes nothing. An example about a fictitious company is in
`trials/knowledge/`. `tranibor knowledge sync <slug>` syncs every source now, and
`tranibor knowledge eval <slug>` runs the eval set and prints recall@5. The command needs an
organisation administrator's token (`agent:manage`). Refresh schedules in the manifest are the
source's `interval_minutes` today.

A document deleted at the source leaves the base **and its index** at the next sync. Each source
shows when it last synced, what it did (added, updated, deleted, skipped and why) and its last
error; each document links back to where it lives. The same bytes twice are one document: a file
changed to the exact content of another document of the base leaves the base rather than keep
serving its old text (`removed_as_duplicate`, with `removed_reasons`). A file that could not be read
during a sync (locked, restricted for a moment) keeps its previous version until the next sync, which
fetches it again even when the source's delta no longer lists it (`retry_pending` counts them).
A base can be **distilled** into a principles skill (`POST …/distill`, **distill** on its page): the
`knowledge-distiller` agent of the catalogue — or the organisation's own version of it, once
installed and edited — reads the converted documents and answers principles, each citing the
document and section it comes from. The platform keeps only principles whose citations point into
the base (the others are listed as dropped), writes `SKILL.md` with each principle's sources and
`references/sources.md` with every document's sha256, and publishes the skill
`<base>-principles` as a new version **`pending_review`**, whatever its risk tier: no agent carries
it until an administrator approves it on the skill's page. The agent ships in the plugin `authoring`
(installed by default by the chart's `plugins.defaultPlugins`): an organisation without it gets no
error page, the estimate says so (Start disabled) and `POST …/distill` answers 409
`distill_no_distiller`, both asking an administrator to install `authoring` (Library, Plugins).

A base is read **in passes**. **Distil** first shows an estimate, with no model call: characters and
tokens, documents, parts, model calls, the model and its price (`GET …/distill/estimate`; "not priced"
when the model has no price in `/admin/models`), and the biggest documents, each with a toggle to leave
it out (`exclude`, globs on the file name such as `*.xlsx`). Confirming starts the run with a cap of the
estimate plus 25 %. The corpus is cut into parts of at most `TRANIBOR_KNOWLEDGE_DISTILL_PART_CHARS`
(300 000 characters, whole documents in file-name order, a bigger document cut on its headings, never
inside a fenced code block, each of its pieces after the first opening with the headings above its first
line so that a principle read there cites `Security > Encryption`, not a section without a name); each
part is distilled once, the candidates are merged (duplicates joined, sources united, none invented),
and the result is published. The page shows the phase and the spend ("map 3/8 - $0.92 spent"). A call
is made only if the spend so far plus its estimate stays under the budget
(`TRANIBOR_KNOWLEDGE_DISTILL_BUDGET_USD`, 10 by default, or the cap if lower): otherwise the run stops,
says so and publishes nothing. A base needing more than `TRANIBOR_KNOWLEDGE_DISTILL_MAX_PARTS` (16)
parts is refused with its biggest documents. Each call is kept by the digest of what it read: a retry
costs nothing, and distilling again after one document changed pays for that document's part only. A
distillation that shows `running` with no progress for 30 minutes no longer blocks a new one.

Batch mode (S4-09, ADR 0190, off by default): with `TRANIBOR_KNOWLEDGE_DISTILL_BATCH=true` the map step goes
through the gateway's OpenAI-compatible batch API (same gateway URL, key and alias as the synchronous call) as one
batch at half the price, and the run ends within a day (polled every `..._BATCH_POLL_SECONDS`, 120). No LiteLLM
enterprise licence is needed: the adapter uses the open `model=` path (ADR 0190, S4-11 amendment). The alias must
be a single OpenAI deployment that the key can list in `/v1/model/info`, and the gateway
must not set `litellm_settings.require_managed_files`. A gateway whose alias points at another LiteLLM (a platform's shared gateway) has no batch
path: the run stays synchronous (ADR 0190, finding of 2026-11-23). The estimate is halved and each part is booked at half its
price; that `kind=distill` ledger line is the cost of record (the gateway's own spend for the key is not read). A
part the batch cannot answer, or a gateway or upstream that refuses it, falls back to the synchronous call.

A distillation is a job (S42-10d, ADR 0092). **Stop** (`POST …/distill/stop`) marks the run `stopped`
at once, names who stopped it and cancels its workflow: the call in flight finishes and is booked,
nothing more is called, nothing is published. **Relaunch** (`POST …/distill/relaunch`) starts the last
run again, whatever its outcome, with its own exclusions and cap unless a body replaces them; the parts
already read are reused, so a relaunch after a failed merge pays for the merge only. The page shows the
run in progress (phase, parts, spend, who started it) and the five runs before it. Every model call is
booked in the cost ledger with kind `distill`, on the base's owning project, or on the organisation when
the base has none: **Spend** shows it under "Knowledge distillations", and `kind=distill` filters the
reports. The merge is streamed, so a long answer is no read timeout.

#### Knowledge bases from a template

A template (and so a plugin) ships the bases its agents read under `defaults.knowledge`, in the shape of
the [`kind: KnowledgeBase` manifest](#a-knowledge-base-as-code) less what the project decides — no `scope`, `projects`, `groups`, `uploads` or `eval`
([ADR 0117](adr/0117-a-template-ships-the-knowledge-bases-its-agents-read.md)):

```yaml
defaults:
  knowledge:
    - slug: product-docs
      name: Product documentation
      serving_mode: index
      sources:
        - name: Repository docs
          kind: git
          config: { url_from_input: repo, ref: main, paths: ["docs/**/*.md"] }
          interval_minutes: 60
inputs:
  - { name: repo, type: github-repo, required: true }
```

- Sources are **git** only. `config.url` names the repository (https), or `config.url_from_input` names a
  template input: `owner/name` reads `https://github.com/owner/name`, an https URL is kept, and a
  `github-repo` input that was not given is the project's repository (`config.delivery.repo.url`).
- **The project's own GitHub repository** is read without a connector, through the deployment's GitHub
  App: the source is stored with `github_app: true` and each sync mints a one-hour token for that
  repository only, `contents: read`, through the installation the organisation claimed (ADR 0073). No
  request sets that flag; editing the source keeps it while the URL stays. Another private repository
  names an organisation `documents/git` connector (`connector:`).
- When a project is born of the template, each base is **created** for it when the organisation has none
  of that slug (`scope: projects`, owned by the project, `created_by: template:<name>`), its sources
  attached and their sync loops started once the project is committed — the first pass syncs. The
  template applied again adds only the sources the base lacks, by name. A base of that slug already served
  to the project is **reused untouched**; one another project of the same template created is **served**
  to this one when none of its sources reads a project's repository; any other is **left alone**, the
  project born without it and the audit log saying why (`template.knowledge.skip`) — a template never
  shows one project's repository to another, nor widens a base an administrator scoped.
- A base marked `per_project: true` is each project's own, slug `<project>-<slug>`, with or without a source
  ([a base each project has its own of](plugins.md#knowledge-bases)).
- A source whose repository cannot be resolved is skipped the same way. A wrong `defaults.knowledge` (a
  source reading an undeclared input, a base twice, a cron under five minutes) creates no project (`422`).
  A network refusal or a missing connector shows on the source at its first sync; it does not refuse the
  project.

#### A knowledge base that is an external index

A corpus too large to hold in the platform (a Confluence of tens of thousands of pages, a SharePoint) lives in
an index the organisation runs, and a base can be a window on it ([ADR 0291](adr/0291-knowledge-at-scale-an-external-index-and-per-document-permissions.md)).
Declare the index once as an organisation connector of kind `knowledge-index` (type `ecphoria`: `base_url`,
`tenant` and a `token` secret holding a `service` key), then create the base with
`"index_backend": "external"`, `"serving_mode": "index"`, `"index_connector": "<connector name>"` and
`"index_config": {"project": "kb", "sources": ["confluence"], "containers": ["ENG"], "everyone_principal": "org:all"}`
(`project` is required; `sources` and `containers` narrow what the base shows; `everyone_principal` is optional).
Agents search and read it through the same `knowledge_search` and `knowledge_read` tools; a citation carries
`source_url`, the page's address at its source, and a search over built-in and external bases together fuses
their rankings (its `mode` is `external` when only external bases answered, otherwise the built-in mode).

**Which regime for which corpus.** Two ways to hold knowledge, and a third that holds none:

| | Built-in base | External index | Live search (`documents` plugins) |
|:--|:--|:--|:--|
| Corpus size | up to `TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS` documents per base (5 000 by default), a few hundred is comfortable | tens of thousands of documents and more: the index's own limits | no corpus: the source answers each question |
| Who cleans the data | the platform: it converts uploads and synced sources to markdown | another system, a document pipeline you run, which extracts, cleans and loads the index | nobody: the source's pages are read as they are |
| Permissions | **per base**: scope, grants and `restricted` decide who reads every document of it | **per document**: the index keeps each document's ACL and the platform sends the principals of the person; the base's own scope and grants decide only who may open the base | the person's **own rights** at the source, through their connected account |
| Freshness | as of the last sync of each source | as of the last load of the index, **including permissions**: a right withdrawn at the source disappears once the pipeline has refreshed the index | live |
| What the platform holds | the documents, their markdown and their index (Postgres) | the base's pointer (connector, project, filters) and nothing of the corpus; it never writes to the index | nothing |
| Search | hybrid: exact (brute-force) vector search plus full text, in the base's `language` | the index's own ranking; the platform fuses several bases by reciprocal rank | the source's own search |
| Uploads, sources, sync, reindex, eval set, distillation | yes | **no**: each is refused (409) with the reason | not applicable |

The limits, plainly. The built-in path holds at most `TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS` documents per base
(raise it between 500 and 5 000, or move the corpus out); its vector search is **exact, with no approximate
(ANN) index**, which is right at that size and is not meant to grow past it. **Per-document permissions exist
only on the external path**: a built-in base never knows which of its documents a person may see, so one broad
site indexed in one built-in base is shown to every reader of that base (ADR 0238 §3). The third way, live
search through a `documents` plugin (Confluence, SharePoint), needs no index and shows exactly what the person
may read, one question at a time; it has no ranking across sources and no citations kept.

**In the console.** *Knowledge → Create a knowledge base* asks **Where is the index?**: *Built in* (today's
form, plus the base's search language) or *External index*, which asks for the `knowledge-index` connector, the
index's project, the optional sources and containers, and the optional everyone principal. A project's own
creation page asks the same question; the *External index* choice is shown to an organisation administrator
only (`org_admin`), because the connector holds a key that may read as any person, and the API refuses a
project owner who is not one (403, naming the organisation's knowledge page). A project owner still creates a
built-in base there, with its search language. The page of an external base shows where it points, what the index holds (documents, sections, restricted
documents, last load) or the index's own error, a search whose citations link to their source, and, for someone
who may widen the base's reach, the connector and its configuration to change. It offers no upload, source,
reindex, distillation or eval set. A search that could not ask an index says which base did not answer and that
the result is incomplete.

**What it cannot do.** The platform holds none of its documents, so an external base takes no upload, no source,
no reindex, no eval set and no distillation: each is refused (409) with the reason. Its page shows what the index
says it holds (`index`), and the reason when the connector is missing or the index refused its key.

**Who sees which document.** The index keeps each document's permissions and the platform sends the principals of
the person it reads for: `user:<e-mail, lower case>`; `group:<external_id>` for each organisation group of the
person that a directory pushed (SCIM, `external_id` set; an internal group has none); `atlassian:<account id>`
when the person has a connected account on a connector whose `url` is on `atlassian.com`; and the base's
`everyone_principal`. A document the person may not see is answered as one that does not exist. A run reads
for the person it acts for (for an external base always, restricted or not); **a run with nobody behind it
(a schedule, a webhook) is sent no principal and gets only the documents that carry no restriction**. The same
holds for a conversation and Ask. The platform's own rules (grants, `restricted`, scope) still decide who is
served the base at all; the index decides which of its documents.

**When the index is down** a search still answers: the base is named in `unavailable` (and a conversation tells
the person the search was incomplete), the other bases answer. A refused credential or a missing connector is a
configuration error shown to administrators (the console's search answers 502 with the reason; a run is only told
the index is not answering).

## 4. Write the policy

```yaml
apiVersion: tranibor/v1
kind: Policy
metadata: { name: team, version: 1, preset: team }
budgets:
  ticket_usd: { default: 8 }
  max_turns:  { implement: 40, verify: 20 }
  max_minutes: { implement: 30 }
  tool_calls_per_run: 20        # catalogue tools; omit for no cap
  daily_project_usd: 50
scope:
  deny_paths: [".tranibor/**", ".choregos/**", ".github/workflows/**", "charts/**"]   # never written, whatever the scope
sandbox:
  unknown_requests: reject      # refuse what the runner cannot classify (default: allow + journal)
  prompt_injection: block       # block (the default) stops the stage before any run; warn journals
  llm_security_analyzer: true   # the gateway masks secrets in what goes to the model (ADR 0084)
  suspend_max_hours: 24         # agent_sandbox only: how long a sandbox waits for an answer; 0 = never
delivery:                       # the software-delivery plugin's section (ADR 0181 C2)
  scope: { max_diff_files: 60, max_diff_lines: 3000 }   # the bounds of `diff_size_max`; a number, or one per size ({ S: 800, L: 4000 })
```

The bounds on a diff, the approval of a merge (`delivery.approvals.merge`, not enforced and refused, like
the other approvals) are the software-delivery plugin's: they live in the policy's
`delivery` section only, and a policy that writes `scope.max_diff_files`, `scope.max_diff_lines` or
`approvals.merge` is refused (`422`), naming the section. A policy stored with `delivery.release_train` still
loads: the section is read and ignored, since the release train was removed
([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)).

Three presets ship (`solo`, `team`, `regulated`) and are a reasonable starting point.

`scope.deny_paths` bounds every run's writes, whatever the work item's allowed paths say: the runner refuses
a write there (the permission request, Claude Code's scope hook and the ACP file system answer alike),
reverts one a shell made anyway, and `scope_respected` fails on a change under a denied path, even when no
allowed path is declared. No scope change grants one. The step's own files, `.tranibor/result.json` and
`.tranibor/outputs/`, stay writable under a denied `.tranibor/**`. The default list is `.tranibor/**`,
`.choregos/**` (the former name: no longer read since 0.34.0, still denied so that a repository that keeps
the folder keeps it out of an agent's reach), `.github/workflows/**` and `charts/**`: a project whose agents change its charts lists its own. On a transition the platform takes, `scope_respected` with `over: work_item` holds the same
paths on the work item's whole diff ([ADR 0171](adr/0171-what-is-merged-is-what-was-judged.md)): the
shipped workflows declare it on their merge transition, so a file under a denied path is not merged
whoever committed it, a person on the pull request included.

**An organisation sets a ceiling that every project policy may only tighten**
(`PUT /orgs/{org}/policy-ceiling`, `org_admin`; *Administration → Policy ceiling*):

**Administration → Policy ceiling** (`/admin/policy-ceiling`) is a form, grouped as the ceiling is: **Budgets** (a dollar cap per
ticket size S/M/L/XL; under *Per-stage budgets*, one per role and size; max turns and max minutes per
role, with a `default` row for every role not named; tool calls per run; daily spend per project;
monthly spend of the organisation), **Attempts** (default attempts, accepted but not enforced;
definition-of-done iterations; attempts per role), **Scope** (files granted without asking, files and
lines in a diff) and **Findings** (per run). The two diff caps are written in the ceiling's `delivery`
section, the `software-delivery` plugin's, which caps the policy's section of the same name; a ceiling
that writes them under `scope` is refused (`422`, naming the section). An empty field is no cap and is left out of what is
saved; the grey figure in a field is what the platform applies when nobody sets one. A value below a
field's minimum is flagged on the field and blocks the save; a refusal from the API (`422`) is shown on
the field it names. Saving reads the ceiling again and changes only these fields, so the **Network
access** card and any other key survive. **Advanced: raw JSON** keeps the whole ceiling editable as
text (it is the way to reach a key the form has no row for).

The same ceiling as JSON:

```json
{"budgets": {"ticket_usd": {"M": 20}, "stage_usd": {"default": {"M": 6}}, "max_turns": {"default": 60},
             "max_minutes": {"implement": 45}, "tool_calls_per_run": 50, "daily_project_usd": 100,
             "monthly_org_usd": 5000},
 "attempts": {"default_max": 2, "by_role": {"implement": 2}},
 "delivery": {"scope": {"max_diff_lines": 2000}}, "findings": {"max_per_run": 3}}
```

`monthly_org_usd` is the one cap that is not a project policy field: what all the organisation's
projects may spend in a calendar month (UTC). Nothing is clamped; it enters every stage's reservation.
A per-role table's `default` caps every role the ceiling does not name; a cap left out leaves projects
free. Values are compared as the engine applies them — a project policy that omits `ticket_usd` gets
the platform's defaults, and those are compared too. Saving a project policy above the ceiling is
refused (`422`, each widened field named, e.g. `budgets.ticket_usd.M: 30 exceeds the organisation's
ceiling of 20`). A policy saved before the ceiling was set is not refused: what runs is clamped to the
ceiling, the policy keeps what was written, and `GET /projects/{id}/policy` (and the project's
settings page) lists each clamp.

The ceiling's `tools` section can only forbid tool scripts ([ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md) §6):
`{"tools": {"scripts": "off"}}` refuses a project policy that offers them — `tools.scripts: offer` or a
role's `per_role.<role>.scripts: offer`, each named (``tools.scripts: `offer` is refused, the
organisation forbids tool scripts``) — and clamps a policy saved earlier to `off`; no agent's own default
(S57-15) goes past it either. `offer`, `null` or no section leaves each project to choose. The form has no
row for it yet: **Advanced: raw JSON**.

**The ceiling's `network` section bounds what projects and agents may reach**
([ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md)):

```json
{"network": {"allow_domains": ["github.com", "pypi.org", "files.pythonhosted.org", "githubusercontent.com"],
             "deny_domains": ["x.com", "tiktok.com"], "per_host_per_minute": 60, "per_run_per_minute": 600,
             "builtin_web_tools": "deny", "user_agent_contact": "security@example.com"}}
```

`allow_domains` is the widest set a project may allow (leave it out for no cap, write `["*"]` for any
public host); `deny_domains` always wins, for projects, agents and every run; the rates are connections
a run may open per minute (per host, and in all); `builtin_web_tools: deny` switches the agent CLI's
own `WebFetch` and `WebSearch` off; `user_agent_contact` is written into the User-Agent of what the
platform fetches for the organisation. Patterns: `example.com` (the host and its subdomains),
`*.example.com` (subdomains only), `*` (for a run, any name of the internet; a private name such as
`vault.corp.internal` or `api.tools.svc.cluster.local` is reached only when it is written); no scheme, port,
path or IP address (a bad one is a 422 naming it). A project policy above it is refused (`network.allow_domains: `api.stripe.com` is outside the
organisation's allowed hosts`), a stored one is clamped when it runs, and the ceiling's deny list is
merged into every project's.

A project's own side is `sandbox.network` in its policy: `allow_domains`, `deny_domains`,
`per_host_per_minute`, `per_run_per_minute` and `builtin_web_tools: allow | deny`. An empty list means
no internet; `deny_by_default: false` is accepted for old files and **ignored** (a
`policy.network_deny_by_default_not_enforced` warning says so): write `allow_domains: ['*']` to open
every public host. `GET /projects/{id}/network` returns what the project's runs really get: the
effective allowed hosts (the repository host is implied), the deny list, the rates, and what the
ceiling clamped.

A run on its person's own subscription (placed on their runner,
[ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) §9)
also gets its provider's hosts, implied like the repository's: its vendor CLI reaches its provider itself,
through its runner's CONNECT listener and the egress proxy. Today that is `api.anthropic.com` for Claude
(`tranibor_core.placement.PROVIDER_HOSTS`). No other run gets them, a gateway run of the same project
included, and every deny list wins over them: a deny list that covers the provider's host refuses the
subscription at placement (`provider_host_denied`). Under `preferred` the run then stays on the platform,
on the gateway, when `sandbox.personal_runner.credential` lists `gateway`; otherwise (the personal
posture's default is `[subscription]`) it is refused with `gateway_not_listed`. The project's page does
not list them, since they belong to a run, not to the project.

An agent version may carry its own `network`:

```json
{"instructions": "...", "network": {"domains": ["pypi.org", "api.github.com"], "per_host_per_minute": 10,
                                    "builtin_web_tools": false}}
```

`domains` absent (or `null`) means the project's list, `[]` no internet, a list only these hosts. Every
host must be allowed by the organisation or the version is refused when created, published or tried
(422, one line per host); the project's own list is checked when a run is admitted: an agent that needs
a host its project or the organisation does not allow does not start (`AgentIndisponible`, not retried,
before any gateway key is minted), and the message names each host and where to change it.

**What a run carries, and what an agent sees when refused.** The orchestrator writes the run's effective
network into its `permissions`: `allow_domains` (the agent's hosts, or the project's, plus the host of the
project's repository), `deny_domains`, `egress: listed` (the list is complete: an empty one means no
internet) and `builtin_web_tools`. A job step gets the project's network; a trial gets the draft's. The
runner's guardrails refuse a request for a host outside the list, a denied host, any host when the list is
empty, and the CLI's own `WebFetch`/`WebSearch` when built-in web tools are off; the refusal names the host
and says to change the agent's Network section, the project's policy or the organisation's ceiling. For
Claude Code, `WebFetch` and `WebSearch` are also denied in its settings. A deployment whose egress proxy
wants run credentials sets `TRANIBOR_RUNNER_EGRESS_AUTH=run` on the orchestrator: the runner then adds its
run id and run token to `HTTP(S)_PROXY` before starting anything. These guardrails are a **net**, not a
wall: see [security](security.md).

**Where each network setting lives in the console.**

- *The organisation's* — **Administration → Network → Settings**, *What agents may reach* (an `org_admin` writes it, a member reads it):
  the allowed hosts (**No cap**, **Any public host**, or **Only these hosts**, one per line), the denied
  hosts, the requests per minute per host and per run, the built-in web tools (inherit, allow, deny) and
  the contact written into the User-Agent. It is the `network` section of the policy ceiling: saving
  reads the whole ceiling again and replaces only that section, so the **Policy ceiling** card (on its
  own page of the administration) and this card never erase each other. A bad pattern (a scheme, a path, a port, an IP address) is
  flagged before anything is sent.
- *The agent's* — the **Network access** section of the agent builder (new agent, new version): **Same as
  the project's policy**, **No internet** or **Only these hosts**, the politeness, and the built-in web
  tools (**As the policy says** or **Off**). A host the organisation does not allow, or denies, is flagged
  under the list; the publication would be refused (422). The folded section says its value in one line,
  and opens by itself when it holds something. The agent's page shows a **Network** line in its definition.
- *The project's* — **Settings → Network access**: first the hosts its runs really get (the project's
  policy under the organisation's ceiling, the repository host marked as implied), the denied hosts, the
  rates, the built-in web tools and what the ceiling clamped; then the project's own side, edited in
  place: the allowed and denied hosts (one per line), the two per-minute caps (empty: no cap of the
  project's own) and the built-in web tools. Saving writes `sandbox.network` into the project's policy
  YAML and keeps every other line, comments included; a policy that does not parse, holds several
  documents or writes `sandbox` in flow style is refused, to be edited in the **Policy** editor. A bad
  host, and what the organisation's ceiling would refuse (a host outside or denied, a cap missing or above
  the ceiling's, web tools the ceiling switches off), are said before anything is sent; the server stays
  the judge (422).
- *What happened* — **Administration → Network → Activity** (`org_admin`): per host, where it was seen
  (egress proxy, runner, tool broker, platform), the decision, the reason, the counts and the projects;
  **Refused only** is on by default, the period is the last 24 hours or 7 days.

**Outbound proxy.** [ADR 0087](adr/0087-an-organisation-has-one-outbound-proxy.md): **Administration → Outbound
proxy** (`org_admin` only) sets the organisation's one proxy for its web search and web reading. Fields: the
switch **Enabled**, the **Endpoint** (`host:port`, no scheme, no credentials), the **Scheme** spoken to the proxy,
the **Username** (a provider's options such as a country or a sticky session go there, as the provider documents
them, for example `user-...-country-fr-session-...`), the **Password** (write-only: it is never shown, **set** says
one is stored, an empty field keeps it, and it is required the first time) and **Applies to** (`web_fetch`,
`web_search`, `knowledge_web`, `search_engines`; the last applies only where the deployment runs the relay). **Save** is disabled while
the endpoint is not `host:port` or no kind is chosen. **Test the proxy** fetches a fixed echo page through the
*stored* proxy and shows the exit IP, the country and the time, or the error; **Remove** asks first and deletes
the sealed password. The API's refusals (409 without a secrets key, 422) are shown as returned.

**MCP gateway.** [ADR 0105](adr/0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md): **Administration →
MCP gateway** (`org_admin` only) sets, tests and removes the organisation's MCP gateway: Tranibor calls a
gateway that fronts MCP servers, it never is one. The **Mode** is `off` (kept, unused), `available` (a connector
may go through it) or `required` (new direct `mcp` connectors are refused and existing ones are not called; the
card lists the ones it stops, and a plugin's server is never stopped). The **Endpoint** is an http(s) URL without
credentials, query or fragment; with **Routing** *in the path* it holds exactly one `{server}`, with *in a
header* it holds none and **Server header** names the header. The **Auth type** is `bearer`, `header` (with the
**Header name**), `oauth_client_credentials` (**Token URL**, **Client ID**, **Scope**, **Resource**, **Token
audience**) or `jwt_assertion` (no secret; the **Audience** is required). The **Secret** is write-only: it is
never shown, **set** says one is stored, an empty field keeps it, and it is required the first time unless the
auth is a signed assertion. **Audience** and **Identity header** configure the signed assertion of the caller's
identity. **Save** opens the gateway's host in the egress allowlist through the usual confirmation when it is
not open yet. **Test the gateway** lists one server's tools through the stored gateway and shows the server,
its version and the tool count, or the error. The *Signed assertion* block gives what the gateway needs: the
**Issuer** and the **JWKS URL**, each with a copy button, the keys, and **Rotate key** (it creates the first key
too). **Remove** asks first; it is refused while connectors go through the gateway, and the refusal names them.

**The library and connectors through the gateway.** Once a gateway is set and not `off`, **Library → MCP
servers** offers *Through your MCP gateway* for every entry whose install routes include it, including entries
that run as a local process or need OAuth, which cannot be installed directly. An entry that only goes through the
gateway carries that badge. When both routes exist the install drawer has a **Route** choice: *Directly*
(Tranibor holds the credential, the default) or *Through the organisation's MCP gateway* (the gateway holds it).
The gateway route hides the secret field and asks for the **Server name at the gateway** (the entry id by
default; letters, digits, dots, dashes and underscores); it sends the route and that name, never a secret. The
result is a connector of type `mcp-gateway` with the config `{server}`. **Administration → Connectors** marks it
*via gateway* with its server name, and declaring an `mcp-gateway` connector there is refused, with a link to
the gateway's tab, while the organisation has no gateway or its mode is `off`.

**Outposts.** [ADR 0147](adr/0147-an-outpost-only-dials-out.md): an outpost is a place of the organisation that
the platform cannot reach, a network behind a firewall for example. A program installed there
(`tranibor-outpost`) opens every connection itself and takes the tool calls routed to it; the platform never
connects to it and stores no address of it. An organisation whose MCP gateway the platform can reach needs
none: use the gateway above. Outposts are off unless the deployment turns them on
([deployment](deployment.md#outposts-adrs-0147-0149)).

**Administration → Outposts** (`/admin/outposts`) is the organisation administrator's: the entry is listed
for whoever holds `outpost:manage`, and the API refuses anyone else. The page lists the outposts with their
status, their instances (approved, pending, revoked) and their presence (*Online*, or when one was last seen),
and creates one from a slug and a name. An outpost's page shows:

- **Instances**, the pending ones first. A pending instance shows the fingerprint of its signing key, and
  **Approve the instance** stays disabled until you tick that it is the fingerprint `tranibor-outpost enrol`
  printed on the outpost's machine; the request carries the fingerprint you confirmed. It also names the
  enrolment token it enrolled with and who issued it. Approving needs a sign-in less than ten minutes old,
  which the instance says before the click: with an older one you are sent to sign in again and come back to
  the page, where the fingerprint is confirmed again. **Revoke** is final, and says so before it is done;
- **Enrol an instance**: *Create an enrolment token* shows, once, the token (single use, 15 minutes), when it
  expires, the door's origin, the keys to pin, the two lines to put in the outpost's policy file
  (`control_plane` and `door_keys`) and the command to run there. *Cancel the token* there, or later under
  **Open enrolment tokens** (the tokens that can still enrol, never their value), makes it enrol nothing;
- **Keys to pin**: the `control_plane` and `door_keys` lines again, at any time;
- **Pause** and **Resume** (a paused outpost says so at the top of its page), **Revoke** (final: every
  instance is revoked) and **Delete**, which the API refuses while the outpost is not revoked or while
  connectors still route to it: the refusal is shown as the API wrote it, with the connectors it names;
- **Recent calls**, newest first, with their state and the code of a refusal. Digests only: the platform
  keeps no arguments and no result of a call. **More** reads older calls until the oldest one (ADR 0206).

A deployment where outposts are off, or whose door has no signing key, says which before anyone tries: the
list page says it at the top and does not offer a creation while outposts are off, and an outpost's page
offers no token. A refusal that comes anyway is shown in the API's own words.

The same from the CLI ([reference](cli.md)):

```bash
tranibor outposts create factory-floor --display-name "Factory floor"
tranibor outposts list
tranibor outposts show factory-floor              # the control_plane and door_keys lines to pin, again
tranibor outposts token factory-floor             # the token, once, with the policy lines and the enrol command
tranibor outposts tokens factory-floor            # the tokens that can still enrol, never their value
tranibor outposts cancel-token factory-floor <id> # that token enrols nothing from now on
tranibor outposts instances factory-floor         # ids and fingerprints, pending ones first
tranibor outposts revoke-instance factory-floor <instance>
tranibor outposts pause factory-floor             # then resume, revoke (final) and delete
tranibor outposts calls factory-floor --state refused
```

`tranibor outposts approve <slug> <instance> --fingerprint SHA256:…` exists and is refused: the API takes an
approval from a person's session that carries a recent sign-in, never from an API token, and the CLI holds a
token. It prints the API's refusal with its code, `approval_requires_session`, and where to approve instead.

**A connector at an outpost** ([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md)). In **Administration →
Connectors**, *Declare a connector* with the type *MCP server at an outpost* asks for three things, and for no
URL and no secret (the server's address and its credential are in the outpost's policy file):

- **Outpost**, chosen among the organisation's outposts, never typed. Each says whether it is online, paused,
  or when it was last seen; a revoked outpost, or one not enabled for tools, cannot be chosen. With no outpost
  yet, the form leads to **Outposts**;
- **Endpoint**, chosen among the aliases that outpost's approved instances announce from their policy file.
  While none announces one (an outpost created before its operator started an instance), the alias is typed,
  and the form says so: an alias, never an address;
- **Timeout (seconds)**, between 1 and 120, 30 when left empty. It bounds the whole call: the wait for an
  instance to take it, then the server's answer.

**Edit settings** on the connector shows the same fields, and an edit is judged as a declaration. The card is
marked *at outpost: factory-floor/tracker*. The API's refusals are shown as it gives them: an outpost the
organisation does not have is a 422 shown on the *Outpost* field; an outpost that is paused or revoked, or
outposts switched off, is a 409 `outpost_paused`. **Discover** may also meet `outpost_offline` (no instance that
serves the alias polled within the poll window), `outpost_refused` (the outpost's own policy refused, with its
code, such as `unknown_endpoint`) and `outpost_timeout`: each is shown with its code, the outpost, the alias and
the outpost's own words. When the outposts' quotas refuse a discovery, the 429 says when to try again.

**Opening a write at an outpost** (S65-17c, [ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §6). Each
discovered tool is born `forbidden`. Under each write of such a connector, and under nothing else, **How it is
delivered** holds the two statements of its rule: *It takes the platform's idempotency key* (`action_key`,
offered only when the tool's input schema has that argument) and *An in-doubt outcome is accepted for it,
explicitly*. Silence opens nothing: setting the write's policy to `allowed` or `approval` sends the statement
ticked with it, in the same request, and a request that says neither is refused with a 422 that names both.
**Set** sends the statements alone (one stated while the write is closed opens it later). Unticking the last
statement of an open write is refused too. The API's sentence is shown, and its words under each statement it
names.

**Where a tool lives, before a run.** An agent's **Access** tab names, for each tool of a connector at an
outpost, the outpost and the alias, and says *Online* or *Offline*: online when an instance that serves the
alias polled within the poll window, the presence the call's own route reads. An offline tool's call fails at
once, so the tab says it before a run does. A paused or revoked outpost says so beside it, and a connector that
routes to no outpost of the organisation names none. A tool of a direct connector is listed as before.

**Audit log.** *Administration → Audit* lists what was done, newest first: the trace's id (its first eight
characters, with a button that copies the whole id), when, who (the name or e-mail, with the id as a tooltip),
the action as a family and a verb with its code beneath, the target, an outcome when the entry says one, and the
organisation when the rows span several. The filters run on the server: the actor by id or e-mail, the action
family (a prefix: `org.connector` is `org.connector` and `org.connector.*`), the kind of target, and a date range.
The search box asks the server too (`q`, 2 to 200 characters) for words in the action, the target's id, the
actor's name or e-mail, the payload's `name`, `slug`, `connector`, `operation` and `project`, and the start of
the trace id; with no start date it reads the last 90 days, and the page says from which day.

What one reads is what one may audit (`audit:read`). Entries that belong to no organisation (sign-ins,
sign-outs, API tokens, platform rights) are the platform's: a platform administrator (the `org_admin` of every
organisation, or whom an extension grants it) reads them all; any other auditor reads only the sign-ins,
sign-outs and re-authentications (`auth.login`, `auth.logout`, `auth.reauthenticate`) of the members of the
organisations they audit, from the day each became a member ([ADR 0357](adr/0357-an-administrator-reads-searches-and-takes-away-the-audit-log-they-may-audit.md)).

**Export (CSV)** downloads what the filters and the search show, from the server (`GET /audit/export`,
`format=csv` or `ndjson`), the payload included as JSON: at most 100,000 entries, the newest, and the
`X-Audit-Export-Truncated` header says when there were more. A CSV cell that a spreadsheet would run as a
formula is prefixed with an apostrophe. Each export is audited (`audit.export`, in each organisation exported,
with the filters and the number of entries; never the searched words). Taking a work item's output away (an
export, or a download of its content) is audited as `workitem.output.export`. An organisation administrator
who reads the journal, transcript or logs of a run they did not start, on a project where they hold no role
of their own, leaves `run.transcript.read`, at most once an hour per person and run.

A row opens the entry's own page,
`/admin/audit/{id}` (`GET /audit/{id}`, same scope as the list: an entry of an organisation you do not read is
"not found"). Its body depends on the action: a change of availability shows previous and new, a plugin upgrade
the versions and digest, a run's cancellation links to the run, and an action the console does not know shows
every field and the raw JSON, so nothing is hidden. On PostgreSQL the page also says whether the entry's content
still gives its hash and whether it links to the previous entry; that is a check of the one entry, and the whole
chain is verified with `tranibor-admin audit verify`.

**Network activity.** What the egress proxy and the runner let through or refused is journaled per run;
`GET /orgs/{org}/network-activity` (`audit:read`: the organisation's administrators and owners) groups
it by host, layer, decision and reason (`allowed`, `denied`, `rate_limited`, `unreachable`) for the last
24 hours, or since `since`, optionally for one `decision` or `project`. The first refusal of a host for a
run is also an event on the work item (`tranibor.network.denied`).

The `opencode` backend would otherwise call home from every run: it fetches its model catalogue
(`models.opencode.ai`), checks for updates and may download language servers, and on the dev tenant each run
showed 8 refused calls to that host here. The runner therefore sets `OPENCODE_DISABLE_MODELS_FETCH`,
`OPENCODE_DISABLE_AUTOUPDATE` and `OPENCODE_DISABLE_LSP_DOWNLOAD` to `1` for it (an agent's own `launch.env`
can still override them); the agent only uses the `choregos` provider of its `opencode.json`.

It would also ask `registry.npmjs.org` for `@opencode-ai/plugin`, once for each config directory it reads (its
global one and the workspace's `.opencode`). The provider package of `opencode.json`
(`@ai-sdk/openai-compatible`) needs no install: it is bundled in the binary. So the runner image carries
`@opencode-ai/plugin` already installed under `/opt/choregos/xdg-config/opencode` (the version is the
`opencode-plugin` line of `versions.lock`, equal to `opencode`), the launch plan points `XDG_CONFIG_HOME` at it,
writes a stub `.opencode/package.json`, `package-lock.json` and `node_modules/.keep` that opencode takes for an
installed directory (a project's own files are never overwritten), and sets `OPENCODE_DISABLE_DEFAULT_PLUGINS=1`.
A run therefore makes no npm call. A project that declares its own opencode plugins still installs them, and
needs the registry in its `network` section.

**The step's instructions are opencode's system prompt** (#2836). Left to itself, opencode sends its own
provider prompt as the system message, a coding-CLI persona of about 10 000 characters ("You are opencode, an
interactive CLI tool…", "minimize output tokens"), and the step's playbook and task arrived as the user message
under it; local models (qwen3 14B and 30B-A3B through the gateway) then ended their turn after the first tool
result. The `opencode.json` the runner writes therefore defines an agent `tranibor` (`mode: primary`, made the
`default_agent`, which `opencode acp` gives the session) whose `prompt` is a short header followed by the
playbook, and the first prompt carries only what follows the playbook: the skills and knowledge indexes, the tool-script
section and the task. In the pinned 1.18.31 an agent's `prompt` **replaces** the provider prompt entirely;
opencode still appends its environment section (the model's name, `Working directory: …`, the platform,
the date), the project's `AGENTS.md`, its MCP servers' instructions and its built-in skills list, so the model
is told its working directory by opencode itself, and the header points at that line. Checked with the real
binary of the runner image over ACP: the system message went from 9 569 characters opening "You are opencode"
to the header, the playbook and that environment section, and the user message holds the task alone. The
playbook is written with its `{` escaped, so a `{env:…}` or `{file:…}` in it is never substituted by opencode.
When the repository has its own `opencode.json` (the runner never overwrites it), or an agent's `launch.files`
brings one, or the workspace holds one an earlier run wrote for another playbook, that file does not carry
this playbook: the playbook then stays at the head of the first prompt, as before.

**Calls the platform makes for an agent obey the same ceiling.** An MCP connector, a knowledge source
(web or git) and a git skill source are fetched by the API, which sees the whole request, so the
organisation's `network` section applies to them twice:

- *when it is declared* (create or update of a connector, a knowledge source, a skill import or
  preview): a host outside `allow_domains`, or matched by `deny_domains`, is a 422 naming the host and
  the rule (`not_allowed`, `denied:<pattern>`);
- *when it is called*: the broker (a run's tool call), a governed write, a connector's discovery and
  every knowledge sync read the ceiling again, because it may have been tightened since. A refused
  tool call answers 403 `network_policy` (the server is never reached) and is journaled under Network
  activity with layer `broker`; a refused knowledge sync fails with the reason in the source's
  `last_error`.

Hosts that are not on the internet (an IP address, a single-label name such as `pfsense`) are not held
to `allow_domains`: the cap bounds the internet, not the organisation's own appliances; the deny list
still applies to a name. A connector whose configuration holds no address (`url`, `base_url`,
`api_url`, `endpoint`, `server_url` or `host`) is not checked.

`per_host_per_minute` throttles the organisation's calls to one host: it counts the tool calls of the
last 60 seconds to that host over every project and every replica (from the cost ledger) and answers
429 `rate_limited` past the cap. A throttled or refused call is not counted, so an agent that keeps
retrying recovers one minute after it stops. Governed writes are checked against the allowed set only
(they are played by a workflow, which retries).

Every request carries `User-Agent: Tranibor/<version> (+<contact>)` (the former product token is not
sent since 0.34.0): the ceiling's `user_agent_contact`,
else the deployment's `TRANIBOR_USER_AGENT_CONTACT`, else the project's page. It is sent on MCP calls,
web crawls, git knowledge fetches and skill downloads. A web crawl also waits between two pages for the
longer of the site's `Crawl-delay` (its
`robots.txt` read under the names `TraniborKnowledge` and `Tranibor`) and
`60 / per_host_per_minute` seconds, and stops, keeping every page it did not reach, when the site
answers 429 (or 503 with `Retry-After`).

**`web_fetch`: how an agent should read the web.** A run whose effective network allows at least one host
(its own list, the project's, the organisation's, plus the repository host) is offered a built-in tool,
`web_fetch`, with no connector and no key. The agent names a URL (`GET` or `HEAD`, `max_bytes` up to
2 MiB); the platform makes the request:

- the host must be in the run's network and not denied; `https`, or `http` on the default port, never
  another port, never credentials; an IP address, or a name that resolves to a private address, is
  refused, and the connection is pinned to the address that was checked;
- the site's `robots.txt` is read (cached for an hour) for the `Tranibor` token: a disallowed path, or a
  `robots.txt` that cannot be read, is a refusal (`robots_disallowed`) and the page is not requested;
- a host is never called faster than allowed: the effective requests per minute per host (counted
  across the organisation), the run's own rate, and the site's `Crawl-delay` give a `429` with
  `retry_after_s` — the agent is told to wait, and a refused call is not counted;
- the request carries `User-Agent: Tranibor/<version> (+<contact>)`;
- at most three redirects, each target going through every check above (a redirect to a host the run may
  not reach stops there);
- the answer is text, HTML (returned as text, scripts and styles dropped), JSON or markdown, cut at
  `max_bytes`; anything else is a `415`. What comes back is third-party text: it is masked and bounded
  like any tool result (#1383), at `TRANIBOR_BROKER_RESULT_MAX_BYTES` (64 KiB by default) — a longer
  page keeps its text up to the bound, ending with `[truncated by the platform: …]`, and what was
  fetched beside it, so the model and a script read the same cut; a job step's page is masked, never
  cut —, then goes through the prompt-injection guard like a connector's answer.

The address is checked like a search query (ADR 0083 §5): if its path or query (as written or
percent-decoded) holds what redaction would change, a remembered secret or a token or credential
pattern, the call is refused with 422 `url_redacted` before any DNS lookup or request, journaled
(`denied`, `redacted`) and not counted. Nothing is rewritten; the agent writes the address without it.

Every fetch is a tool call: it counts in `tool_calls_per_run`, writes a ledger row (`provider:
web:<host>`) and a `tranibor.tool.called` event, and is journaled under Network activity with layer
`broker`. `web_fetch` is the only place where method and robots.txt can hold for what an agent reads:
the egress proxy cannot see inside TLS. An agent that is still allowed its built-in `WebFetch`
(`builtin_web_tools`) can bypass it, so organisations that want every read governed set the ceiling's
`builtin_web_tools` to `deny` and tell their agents to use `web_fetch`. Its name is reserved: a tool of
the catalogue or of a plugin with the same name makes the tool list answer 409.

**`web_search`: how an agent should search the web (ADR 0083).** A search query is outbound text written
by an agent that has read the work item: what matters is what the search provider keeps. The built-in
`web_search` is **closed until the organisation opens it** in its policy ceiling:

```yaml
web_search:
  mode: allow                    # default deny: not offered
  backends: [brave, staan]       # optional: the backends allowed; none listed: any shipped one
  max_query_retention_days: 0    # optional cap; null: none
  allow_query_reuse: false       # default: a backend that trains, ranks or re-indexes on queries is refused
  regions: [us]                  # optional: where queries may be processed, such as us or eu
```

The backend is an organisation connector of kind **Web search** (`brave`, `tavily`, `staan`, `firecrawl`, or
`http`, an engine you declare yourself), its key sealed in the API. None is a default: each organisation
chooses its engines, and a project uses the connectors enabled for it. `firecrawl` is **self-hosted only** (ADR 0086): its `base_url` is required and
Firecrawl's cloud (`*.firecrawl.dev`) is refused. Each type declares what it does with queries; the shipped ones declare **every
field unknown** (their terms were not reviewed), and an unknown value fails every bound that reads it.
To use one under a cap, state your contract in the connector's **Data handling** fields (Admin, Connectors:
retention in days, reuse yes or no, region, and the terms reference, for example retention 0, reuse no,
terms "contract ref, §4"; stored as `data_handling` in the connector's configuration). The form shows what
Tranibor declares for the backend and refuses a widening or a missing terms reference; a declaration can
only be made stricter, and the terms reference is required. A project's policy can narrow (`web_search:
{mode: deny}`, a shorter `max_query_retention_days`) but never widen the ceiling; the `regulated` preset
sets `max_query_retention_days: 0` and `allow_query_reuse: false`.

**Query reuse is accepted twice, or not at all.** An engine that reuses queries, or does not say whether it does
(`staan`, and any engine you declare without a contract), is asked only where the ceiling's
`allow_query_reuse` is true **and** the place that searches accepts it too: a project in its own policy
(`web_search: {allow_query_reuse: true}`), a member's space through the organisation's space policy
(`search_query_reuse_allowed`, Administration › Spaces, off by default), since nobody edits a space's own
policy. A discussion with an assistant runs in the person's space, so it follows the second. When another
engine serves the space, the assistant's readiness names the engine its discussions never ask
(`web_engine_not_used`), with the reason and, when the space policy alone keeps it out, where to decide it.

**Adding an engine** takes no release ([ADR 0386](adr/0386-a-search-engine-is-a-declaration-and-the-next-one-answers-when-one-cannot.md)):
the type **Another search engine** (`http`) asks for its address, the name of its parameters and where its
results are, for any engine that answers JSON. It is called `http/<engine>` in the ceiling, the costs and the
journal, and the ceiling must list it: a ceiling that lists no backend opens the shipped engines only.
**Several engines** are asked in the order of their `priority` (the lowest first, then by name). When one
cannot answer, the next one does, among those the ceiling and the policy accept, and two at most for one
question. The search is booked to the engine that answered; the event names the others (`search_tried`) and
says of each whether the question was sent to it (`asked`). An engine that was asked and could not answer has
a line in the costs too, at zero: the question left, so it counts in that connector's `requests_per_minute`.
An engine passed over before it was asked (the network policy, its rate, a key that cannot be read, a
declaration that cannot be built, an outbound proxy that cannot be used) has none, and is not one of the two.
An engine without a date filter (Staan) says that `recency` was not applied. In a discussion, the step names
the engine that answered ("Searched the web with Staan"), beside the pages the answer cites: the person knows
who read their question.

The agent sends `query` (up to 400 characters), `max_results` (up to 10), optional `site` (a host name)
and `recency` (`day`, `week`, `month`, `year`). It gets links and snippets, never pages, each with
`fetchable`: whether the run's network lets `web_fetch` read it. A query that holds what looks like a
secret is refused (`query_redacted`): nothing is sent and nothing is booked to any engine, in a run as in
a discussion (the refusal stays in the events). The backend's host stays under the
organisation's network ceiling; `requests_per_minute` on the connector (30 by default) bounds the
organisation's queries per backend (`429`, `retry_after_s`). Each search counts in
`tool_calls_per_run`, writes a ledger row `search:<type>` at the connector's `price_usd_per_query`, and
emits `tranibor.tool.called` with the query's SHA-256 and length, never its text. Snippets are
third-party text and go through the prompt-injection guard.

In a discussion (Ask), each result carries the number `n` the answer cites it by, and a result the answer
cites, by `[n]` or by its link, is a `web` source of the turn with the result's title and link, counted in
`reach.web_pages`; a result the answer leaves aside is not a source. `web_fetch` reads a page only on a host
the network of the person's space allows ([ADR 0238](adr/0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md)
§4): a result on any other host says so to the model, which answers from its snippet and says the answer
rests on a snippet, never that it tried to open the page.

**Turn and loop limits are enforced by the runner**, not only written in the prompt. Each tool call
the agent makes counts as a turn: past the stage's `max_turns`, the runner cancels the ACP session
and the stage fails with `reason: max_turns`. The same tool with the same arguments
`TRANIBOR_RUNNER_LOOP_THRESHOLD` times in a row (5 by default; 0 disables) stops it with
`reason: loop`. Either way the agent's partial work is published like any failed stage's, and the
journal says `run.stopped`. When two consecutive attempts of a stage fail the same way (same
reason, same first line of summary, numbers aside), the interpreter escalates instead of spending
its remaining attempts.

**The kernel confines the agent's process** before it starts ([ADR 0094](adr/0094-the-kernel-confines-the-agent-at-launch.md)): it may write only beneath the workspace, `$TMPDIR` (its `$HOME`) and `/dev`, and, when the run has an egress proxy, open TCP connections only to the proxy's port and the platform endpoints it reaches directly — a `curl --noproxy` to a public host is refused by Landlock, not by a guardrail. `TRANIBOR_RUNNER_CONFINEMENT` (in the chart's `runner.env`) sets `off`, `best_effort` (default: what the kernel supports, the rest journaled) or `enforce` (no Landlock, no agent: exit code 90). The run's journal says what applied: `agent.confinement`. Landlock needs kernel 5.13 for files and 6.7 for ports, and does not exist under gVisor.

**Fewer tokens per run** ([ADR 0055](adr/0055-fewer-tokens-per-run.md)) is off unless the policy
asks, and the deployment can still refuse it (`TRANIBOR_CONTEXT_REDUCTION=off`):

```yaml
context:
  shell_filter: rtk             # none (default) | rtk: shell output filtered before the agent reads it
  compression: headroom         # none (default) | headroom: tool results compressed, originals kept
  headroom_profile: coding      # coding | balanced | general
  on_unavailable: bypass        # the proxy does not start: bypass (journaled) or fail the stage
  rtk_exclude_commands: ["git diff"]   # left raw
  per_role:
    review: { compression: none }      # a reviewer reads raw tool results
```

The contract carries these switches; the runner does not act on them yet (stream S37).

**Tool scripts** ([ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)) let the agent
call its run's tools from a script it writes, through the runner's tool bridge, so that chained calls
and their raw results stay out of the model's context. They are off unless the policy offers them or the
run's agent makes them its default (below); the
organisation's ceiling can forbid them; and the organisation switches them for all its runs (S57-05b):
its setting `tool_scripts` is `enabled`, `disabled`, or `null` to follow the deployment's default
(`TRANIBOR_TOOL_SCRIPTS`, off unless the operator turns it on). The operator also keeps a brake
(`TRANIBOR_TOOL_SCRIPTS_ALLOWED`) that refuses them to every organisation, whatever its setting says
([the deployment guide](deployment.md)). An organisation administrator switches them on with

```bash
curl -X PATCH "$TRANIBOR_URL/api/v1/orgs/<org>" -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -H 'Content-Type: application/json' -d '{"tool_scripts": "enabled"}'
```

(`"disabled"` switches them off, `null` returns to the deployment's default; anyone else gets `403`, and
each change is audited as `org.update` with its before and after), or on *Administration → Tool scripts*.
Then each project's policy offers them:

```yaml
tools:
  scripts: offer                # off | offer; absent: the agent's default, else off
  max_concurrent_calls: 4       # 1-16: calls of one run the bridge relays at once
  per_role:
    review: { scripts: off }    # a reviewer reads every result itself
```

An unquoted `off` is read as `off` (YAML 1.1 reads it as `false`).

**An agent's measured default** (S57-15, [ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)
§9). An agent's catalogue entry may make tool scripts its default, in its plugin's agent file
(`agent.spec.tools`), once the eval matrix measured that its runs cost less per success and succeed as often
with them; `netops` does from its plugin's 1.1.0:

```yaml
agent:
  slug: netops
  spec:
    tools: { scripts: offer }   # off, or no `tools`: no default
```

It is a default, never a right. For each stage the orchestrator decides, strictest first: the deployment's
brake, the organisation's switch, the organisation's ceiling (`off` forbids them); then **the policy when it
says something for the stage's role** — that role's `per_role.<role>.scripts`, else `tools.scripts`; then
the agent's default; else off. So `tools: {scripts: off}` keeps every agent's default out of the project,
`per_role: {review: {scripts: off}}` keeps it out of one role, and a policy that writes no `scripts` lets
it in. `max_concurrent_calls` is always the policy's (4 when it says nothing). An eval cell's door ignores
the agent's default, as it ignores the policy. A policy saved by 0.23.0 to 0.24.0 stored `scripts: off`
whether or not its author wrote it (the default then was written out): it still says `off`, and keeps the
agent's default out until it is saved again from a YAML that does not write `scripts`. The agent's
definition page shows the default under **Other fields** (`tools`); the project's **Tools** card says when
the policy sets nothing. A call from a script is governed
exactly as the model's: the same allowlist, cap, approvals, ledger row and `tool.called` event. The
orchestrator resolves the setting per role into the stage input's `tools.scripts`
(`{max_concurrent_calls: n}`), and leaves the key out when it is off, so a runner older than ADR 0122
never sees it; an eval cell's door is the cell's, `mcp` or `scripts`, whatever the policy says (S57-09,
[the eval matrix](runbooks/live-eval-matrix.md#the-matrixs-dimensions)). The runner's
tool server serves the bridge when the stage input offers it (S57-07): its routes, bounds and journal
events are in [the deployment guide](deployment.md#the-tool-bridge).

**What a script can do** (S57-08). When a stage is offered scripts, the runner writes, for that run and
outside the repository, a Python library of the run's tools (`$TRANIBOR_TOOLS_DIR`, on the agent's
`PYTHONPATH`): `from choregos_tools import pfsense` then `pfsense.list_firewall_rules(interface="wan")`,
one module per server (the part of a tool's name before `__`; `web_fetch`, `web_search` and catalogue
tools are in `platform`), one function per tool, whose docstring is the tool's description, its access
(`read`, `write`, `approval`) and its input schema; `call("<tool>", **arguments)` reaches a tool by its
name, `search("<words>")` finds one, and `$TRANIBOR_TOOLS_DIR/INDEX.md` lists them all. The library is
the standard library only (Python 3.9 or later), so any interpreter of the agent's runs it. The agent's
first prompt gains a section, "Calling tools from a script", after its own instructions and before the
task (S57-11b: at the tail of the task, after its output contract, no model of the first live matrix used
the library); it says that a tool `<server>__<tool>` is the function `<server>.<tool>(...)`, names the
run's modules and one of its tools under both names, says when a script pays (three or
more dependent calls, a loop, a result to filter or join, also when the agent's instructions name the tools
to read), to print only what the next decision needs
and never a secret, to write scripts in `$TMPDIR/choregos/scripts/`, never in the repository, and that a write
may come back as a proposal; the agent may write a script there with its file-write tool as well as from its
shell, the one place outside the workspace its write guards allow, and only when the stage is offered scripts; a stage that is not offered scripts gets neither the library nor the section, and
its agent's environment is unchanged. Each call is a call of the bridge, governed as any other, and
what it gives the script is typed so that a script cannot read one outcome as another:

| The platform answered | The script gets |
| :-- | :-- |
| `200` | the result, the data the model reads of the same answer: an MCP result's `structuredContent` when its text is the structure serialized or the tool declares an output schema; `{"text", "structured"}` when its text says something else (`platform.web_fetch(url=…)["text"]` is the page, `["structured"]` what was fetched, #1373); without a `structuredContent`, its text, parsed when it is JSON; any other JSON (a catalogue tool's) as it came |
| `202` naming an action | a `Proposal` (`action`, `status`, `decision_path`, `message`), printed `PROPOSED, NOT DONE: …` (a person decides) or `NOT FINISHED: …` (a governed write still running): **not executed** |
| problem `429` "Tool call cap reached" | `CapReached` raised; `remaining()` is 0 |
| `451` | `Withheld` raised: the result was withheld as a suspected injection, its `suspicions` named |
| any other status of 400 or more, or an MCP result marked `isError` | `ToolError(status, body)` raised (`CapReached` and `Withheld` are `ToolError`s too) |
| `suspicions` beside a result | the result, and one line per reason on standard error: `[choregos] result of <tool> flagged as a suspected injection: <reason>` |
| a result the platform cut to its size bound | its text (a page cut: `{"text", "structured"}`, the text ending with the platform's marker), and a line on standard error that says so: ask for less |

`remaining()` gives the calls the run's cap still allows, after the last answer. A `503` from the run's
tool server (a sidecar that has not yet read whether the run is offered scripts) and a tool server that
is not listening yet are tried again a few times; nothing else is retried. The first call of a script
sends its text to the bridge, once, and every call its SHA-256, so that the run's journal holds the
script beside the calls it made (`tools.script`, `tools.script.call`); a script piped on standard input
(`python3 - <<EOF`) has no file, and its calls carry no digest. What the tools return stays in the
script: the model reads what it prints, and the gateway's LLM guard still reads that.

**What the console shows of them** (S57-10). The run page's **Tool scripts** card groups the calls each
script made under it: its digest (the first twelve characters, the whole one on hover), its text, folded,
in monospace, with a copy button, and its calls in order with the tool, the status, the duration and the
size of the answer. A `202` reads **Proposed — not executed** and links to the action it created: the
bridge's journal line keeps the action's id (`action`). A line written before that (or one without an id)
points to the project's actions instead. A script whose
text never reached the bridge says **Text not recorded**, and so do the calls of scripts piped on standard
input, which are grouped together because nothing tells them apart. The calls the model made itself stay
in the run's activity. The project's **Agents** settings show, in **Tools**, the policy's `tools.scripts`,
`max_concurrent_calls` and per-role overrides, read-only (they are edited in the policy's YAML, under
**Guardrails**), and say when the organisation's ceiling forbids tool scripts.

**A policy does not decide who approves a work item.** People are declared in the **workflow**: a
transition `by` a human actor, or a governed action with an `approval`
([Deploy with Argo CD](#deploy-with-argo-cd)).

`approvals.*` (`spec`, `merge`, `prod`, `scope_change`), `attempts.default_max` and
`review.require_human_for_risk` are still part of the schema, but **nothing enforces them**: no one
is asked ([ADR 0044](adr/0044-people-are-declared-in-the-workflow.md)). They are therefore refused
when written ([ADR 0101](adr/0101-governance-the-platform-does-not-enforce-is-refused.md)): saving a
policy that sets them (a rule other than `required: never`, a non-empty list) answers `422` with
one `policy.*_not_enforced` code per key, and so does creating a project from a template whose
policy carries them, a `plugin:` template included (the error names the template). The same goes
for a workflow: `review.humans` (other than `required: never`) and a `review.agents` entry that is
not the transition's `by` actor are errors, because nobody is asked and nothing runs. Documents
stored earlier keep loading; editing them requires removing the keys. The `advanced` template is
version 3 and no longer promises a maintainer review. `review.cross_backend` is enforced.

## 4 bis. Governed actions

A write into a system that is not ours — create an account, order a laptop, deactivate a badge —
is a **governed action** ([ADR 0035](adr/0035-governed-actions-in-the-core.md)): proposed,
decided by people, then run by the platform in Temporal, **never inside the request that
approves it**.

```bash
curl -X POST $API/projects/acme:hr/actions -d '{"kind": "entra.create_user",
  "title": "Account for Léa", "params": {"upn": "lea@acme.example"},
  "effects": [
    {"effect": "connector.call",
     "with": {"connector": "entra-acme", "operation": "create_user",
              "arguments": {"upn": "{{ params.upn }}", "display_name": "Léa Martin"}},
     "compensate": {"effect": "connector.call",
                    "with": {"connector": "entra-acme", "operation": "disable_user",
                             "arguments": {"upn": "{{ params.upn }}"}}}},
    {"effect": "connector.call",
     "with": {"connector": "entra-acme", "operation": "add_to_group",
              "arguments": {"upn": "{{ params.upn }}", "group_id": "devs"}}}],
  "approval": {"approvers": [{"role": "project_owner", "min": 1}], "step_up_minutes": 10}}'
curl -X POST $API/projects/acme:hr/actions/<id>/decision -d '{"decision": "approve"}'
```

- **Deciding** takes a human session (an API token or an MCP client proposes, never decides), at
  least the rank an approver rule asks for, and — to approve — an authentication younger than
  `step_up_minutes` (else `401 step_up_required`, and the console re-authenticates). Whoever
  proposed, or owns the agent that proposed, does not decide. A rejection gives its reason. With
  `min: 2`, two different people approve. Of two concurrent approvals, one starts the action; the
  other gets `409`. An approver rule may also name a `group` (`{"role": "developer", "group":
  "netops-approvers"}`): the decider must then belong to that identity-provider group too, as its
  last OIDC sign-in stated it. The organisation names one per write operation with
  `PATCH /orgs/{org}/connectors/{name}/operations/{op}` `{"approver_group": "netops-approvers"}`
  (a group of the organisation's own, [ADR 0160](adr/0160-groups-belong-to-the-organisation.md), counts as the
  identity provider's),
  and the actions an agent proposes through it carry that rule (ADR 0052).
  A human group (a workflow actor's `group`, an approver rule's `group`, a knowledge base's group
  scope or grant) may arrive from the identity provider bare (`architects`) or as
  `tranibor:<org>:<group>`; the second counts only in `<org>` (S40-27).
- **Approving with changes** ([ADR 0251](adr/0251-an-agent-learns-what-became-of-what-it-proposed-and-an-approver-may-answer-it.md)
  §5): an approver who finds one wrong argument in a call an agent's run proposed may approve it changed,
  `{"decision": "approve", "reason": "8443, not the admin UI", "arguments": {...}}`, instead of rejecting it. The
  changed call is checked as a new call of that run would be: outside the operation's schema or a level's
  constraint it is a `400` (`arguments_outside_grant` names the level and the path), and nothing is kept. Whoever
  changes the call wrote what will run, so their decision is **one** approval and another approver must approve
  the changed call; an approval given before the change approved another call and no longer counts. Under a rule
  of `min: 1` (or for the sole member of a personal installation) nobody would confirm the change: it is refused
  `422`, and the approver rejects with a message the agent reads. The decision keeps `arguments` and `replaces`,
  and the action's effect runs with the change. A workflow's action is not changed this way: its parameters
  come from its work item.
  In the console, the action's page (`/p/<project>/actions/<id>`) says first why a person decides it (the
  level whose approval condition matched and the argument, from `approval.reason`), then the rule (how many
  approvals, from which role, and how many stand for the call as it now is). Under a rule of two approvals or
  more, the decision box of an agent's call offers *Approve with changes*: the call's arguments, one
  row each, prefilled with what the agent proposed (S56-07); the button stays closed until one differs.
  Under a rule of one approval it says to reject with a message instead, and above the reason field it says that
  the agent reads it. The decisions list each changed argument as proposed and as it will run, and whether the
  changed call still waits for another approver or who confirmed it; a rejected action shows its reason and who
  gave it (S90-21).
- **What the agent learns of its proposal** ([ADR 0251](adr/0251-an-agent-learns-what-became-of-what-it-proposed-and-an-approver-may-answer-it.md)):
  a decision's reason is what the agent reads, as data (the injection guard reads it like any text from
  outside the frame). Three ways reach it:
  - the frame tool `get_action {action}` reads an action its own run proposed: its status, its decisions
    (who decided is a role, `approver` or `policy`), a rejection's reason, and the result or the error once
    settled (`GET /internal/runs/{id}/actions/{action}`; any other id is a `404`);
  - a step may end `needs_human` with `awaits_actions: [ids]` in its result (at most 10). The ids its run
    proposed through a tool are waited for instead of a person: the question names them, each settlement
    wakes the work item, and once every one has settled (`succeeded`, `failed`, `rejected` or `in_doubt`)
    the platform answers the question with their outcomes and the step resumes as after a person's answer,
    in the same run where the executor suspends. A person may still answer first; after 24 hours without
    every settlement, the question is a person's alone. An id the run did not propose is ignored; with none
    left, the step asks a person as before;
  - the next stage's context lists, under "Actions earlier stages proposed, and what became of them", the
    actions the work item's earlier runs proposed that settled after their run ended or are still pending
    (`proposed_actions` in the context pack, at most 20), with a rejection's reason and a failure's error.
- **Approvers from the work item** ([ADR 0196](adr/0196-an-actions-approvers-come-from-its-work-item.md)):
  in a workflow's action, an approver rule's `group` may read ONE declared field,
  `{"role": "approver", "group": "owners-{{ fields.tool }}"}`, and `excluded` lists who may not
  decide, whatever their rank — an address, or one field each:
  `"excluded": ["{{ fields.upn }}", "{{ fields.requester }}"]`. Both are rendered when the action is
  proposed and stored rendered. A group whose field is absent or empty refuses the proposal (the
  transition's `on_fail`); an exclusion that renders empty excludes nobody; an excluded person —
  an organisation administrator included — gets `403`. The validator refuses any other template, and
  a field `metadata.inputs` does not declare. Keep a literal prefix (`owners-`): the field then only
  chooses among the groups the organisation named that way, and the rank is still asked.
- **When what it was proposed for is over**: an action still waiting can no longer be approved once its
  project is archived or its work item ended without success (stopped, abandoned, declined). The approval
  answers `409` with the reason, a rejection is still taken, and the action leaves the inboxes (`GET
  /me/pending`, `GET /orgs/{org}/actions?status=pending_approval`, the MCP door). A work item that ends
  rejects the actions that waited for it, in the platform's name, with an `action.end` line in the audit log;
  archiving a project changes no action. On a work item that ended with success, only the actions of its
  transitions are over: one an agent proposed through a tool may still be approved after the delivery.
- **Running**: the approval starts `ActionWorkflow` (`action-<id>`) once it is committed, and
  answers at once. If Temporal was unreachable at that moment, the action stays `approved` and every
  API replica starts it again within about a minute; a workflow started for an action that is not
  approved runs nothing and leaves it as it was ([ADR 0085](adr/0085-the-approved-row-is-the-outbox-of-a-governed-action.md)). Each effect
  is recorded under its key (`<action>:<n>`) **before** it is attempted and confirmed after: a
  retried effect finds its key done and does nothing twice; one left started by a dead worker is
  attempted again — effects are idempotent by construction. A transient failure (`429`, `503`,
  network) is retried with backoff; a refusal (an account outside the administrative unit, a
  forbidden operation) stops the action, and what was done is **compensated in reverse** — the
  action says what it could not undo. Parameters are Jinja (sandboxed) over `params` and the results
  of earlier `effects`; a compensation also sees its own effect's `result`.
- **In doubt**: one effect cannot be made idempotent by the platform, a write through an
  [outpost](integrations.md#a-tool-server-at-an-outpost-adr-0149), whose server Tranibor does not
  see. It is delivered **at most once**. When an instance of the outpost took the write and its
  answer never came back, nobody knows whether the server made it: the effect and the action end
  **`in_doubt`**, where the platform stops, as at `succeeded`, `failed` and `rejected`
  ([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §5). Such an action is **never replayed
  by itself** — an agent that repeats the call gets the same action back, in doubt (a tool
  error `504` whose `code` is `action_in_doubt`) — and **nothing it had done is compensated**: the
  effects before it stay done, the ones after it did not run. Both would act on a state nobody
  knows. **What a person does**: read on the action's page which tool was sent, to which outpost
  and endpoint, which instance took it and when (the journal's effect carries them under
  `result.in_doubt`, with the digest of the arguments, never the arguments), check the system
  behind the outpost, and **settle** the action with what they found, on its page (*What a person
  found*) or with `POST /projects/{id}/actions/{action_id}/settlement` (`outcome`, a `note`, and
  with `made` the `result` they read there). **Made**: the effect is recorded `done` with that
  result (the effects after it may cite it), the action is `approved` again and its workflow runs
  once more: the journal answers what was done, the effects after the write are played, and a
  later failure compensates as for any action. **Not made**: the effect is recorded `not_made`,
  never attempted, and the action fails, compensating what it had done before. Settling is guarded
  as approving is (a recent sign-in in a human session, an approver's rank and group, and whoever
  proposed the action, or owns the agent that did, does not settle it); the effect keeps what was
  sent with the settlement; settling again with the same outcome changes nothing, the other is a
  `409 action_already_settled`. The event is `tranibor.action.settled`, the audit line
  `action.settle`. Until it is settled, a work item whose transition proposed it waits where it
  is, as it waits for an approval nobody gave: reading the doubt as a failure would follow
  `on_fail` and propose the action again, a second delivery of the write. Once settled, the
  action's end (`succeeded` or `failed`) moves the work item on. An effect that **waits for its
  evidence** ends in doubt too when the evidence says doubt, or when none came and the effect declared
  that silence is one ([ADR 0394](adr/0394-a-phone-reports-and-sends-for-an-app-and-decides-nothing.md)
  §6); so does a write a plugin's server says it cannot tell about
  ([plugins](plugins.md#when-the-server-cannot-tell-whether-it-wrote)). A proof that comes later settles
  an awaited doubt by itself, unless a person settled it first. The one exception is a write whose rule says its tool takes the platform's
  idempotency key (`platform_arguments: ["action_key"]`): after a doubt the effect's own retries
  deliver it again with the same key, and the action is in doubt only if every delivery was.
  The event is `tranibor.action.failed` with `status: in_doubt` in its data; `GET
  /projects/{id}/actions?status=in_doubt` lists them.
- **Proving**: an effect can make the action wait for the proof that it served — the next report
  of a collector, say — until a deadline: the action shows `awaiting_evidence`; a contrary proof, or
  none in time, fails it and compensates what was done.
- **Reading**: `GET /projects/{id}/actions/{id}` gives the decisions (who, when, how fresh their
  authentication was) and the **journal** — every effect's key, attempts, answer or error. Events
  `tranibor.action.*` tell the same story on the ticket. In the console, every action has its page,
  `/p/<project>/actions/<id>`, where it is decided. An action the ontology persisted before it was
  removed (origin `ontology`, ADR 0181 O4-1) is read there like any other, and the former
  `/p/<project>/proposals[/<id>]` links redirect there.
- **Waiting for a person**: the console's **inbox** (`/inbox`, top bar, with a count) lists what
  cannot move until someone decides, across the organisation's projects: tickets stopped on a human
  request (approval, question, scope change, task — overdue first, then the nearest due date, then
  the oldest), decided in place as on the board, the actions waiting for approval, the hosts
  waiting to be opened and the budgets crossed. It is one list and one detail: each entry is classed
  by what it expects of you — **To fix** (an approval the orchestrator raised because a stage cannot
  start or finish on its configuration, `payload.reason` `configuration` or `no_branch`: approving it
  does not unblock it, fixing the configuration and replaying the stage does), **To decide** (an
  approval, a scope change, a governed action, a host, an MCP server a member asked an administrator
  to install), **To answer** (a question), **To do** (a task,
  whose whole form is shown in the detail) and **To acknowledge** (a budget) — with a filter for each
  need, a search over titles, ticket keys and projects, and the chosen entry shown whole on the right,
  where it is decided; once decided, the next one takes its place. J and K, or the arrows, move through
  the list while it has the focus; A approves the chosen entry when one gesture decides it (an approval
  or a scope change addressed to you, a host for an administrator; never a stage to fix), and R goes to
  the decision's first field (the reason for sending back, the answer, the task's form). The chosen
  entry is in the address (`?item=`), and the list renders a hundred rows at a time (**Show more**). Its entries come in two tabs: **Addressed to you**, the requests the decision route would let you answer (your
  group, or you, after the SLA your group too; read from `GET /me/pending`), each with its decision
  gestures; and **Addressed to others**, which names the group or the person and offers no gesture.
  The API refuses a decision from anyone the request does not name (403, the group or person named),
  an organisation administrator's override excepted, which is audited. The former `/approvals` link
  redirects there. There are two inboxes: the organisation's, which a
  **Project** filter (`/inbox?project=<slug>`) narrows to one project, and each project's own
  (`/p/<slug>/inbox`, the **Inbox** entry of the project's sidebar), which lists and counts only
  that project's tickets, actions and project budget alerts. An agent's budget alert stays in the
  organisation's inbox, because an agent serves several projects. Acknowledging a budget alert takes
  it out of everyone's inbox, so it needs the **project owner** role or above: on that project for a
  project's alert, in the organisation for an agent's. Every member still sees it; the
  **Acknowledge** button appears only to those who may (`can_acknowledge` on each alert), the
  others read who can. The budget alerts come fifty at a time, newest first: **More budget alerts**
  under the list asks the next fifty, and a project's inbox asks the server for that project's alerts only
  (ADR 0206). An assistant has one budget for the whole organisation's month
  (`per_installation_month_usd`: the manifest's, or the installation's override, which its manager edits on the
  assistant's page); once spent, its discussions and scheduled tasks are refused. It is warned at **50, 80 and
  100 %**, once each per month, in the inbox of the organisation's administrators and of the assistant's owner
  groups (nobody else sees or acknowledges it), and to the organisation's own notice destinations (event
  `assistant.budget`). The alert carries the installation's total and names no person.

The core ships four effects. `connector.call` is an operation of a connector of the organisation,
its key resolved by the platform, its arguments checked against the operation's schema; what an MCP
tool returns **structured** (`structuredContent`) is its result, so a later effect cites
`effects[0].serial` as it would for a typed connector. An `approval` operation runs here — the
action was approved; one this **project** cannot use — the organisation forbids it, the project
tightened it to `forbidden`, or its groups are not the project's — never does, and an action
calling it is refused when it is proposed (`422`). `check` is a check that touches nothing
outside: a condition, rendered with the earlier effects' results, that must be true — otherwise the
action fails, named by its `reason` (`condition: "{{ effects[1].active }}"`); it is `allowed`.
`verifier` (with `motif`) is the name it had before S39-11: it stays registered as an alias, so a
workflow or an action written with it keeps running; write `check` and `reason` from now on.
`work_item.file` ([ADR 0197](adr/0197-a-workflow-files-a-work-item-in-another-project.md)) files
a work item in **another project** of the organisation, through that project's tracker — internal,
Jira, GitHub, GitLab or a plugin's — as a person's request is filed there: `{project: <slug>, title,
body, labels}`; it answers `{project, key, url, work_item_id}`, so a later effect cites
`effects[0].key`. The target project must list the source in its config's `accepts_items_from`; the
work item is filed, not started (the target's people or start rules start it), its body saying which
work item filed it; its labels, with `from:<source>`, choose its workflow in the target's routing and
reach an external tracker (an internal one keeps none). Played again under the same key, it files
nothing twice. It is `approval`: a person decides.
`tracker.update` ([ADR 0232](adr/0232-a-workflow-s-action-writes-on-its-work-item-s-tracker.md)) writes on
the action's **own** work item, through its project's tracker: `{fields: {<name>: <value>}, note: <text>}`,
at least one of the two. The fields go through the tracker's own rules (ServiceNow writes impact, urgency,
category, subcategory, the assignment group, the assignee and the configuration item, never `priority`); a
field it refuses refuses the action. The note is the tracker's status-style note (a work note on
ServiceNow, never a comment the caller sees), marked by the effect's key, so a replay leaves one. It answers
`{key, fields, note, tracker, written}`; an internal tracker writes nothing outside (`written: false`). It is
`approval` and has no compensation: put it last.

**An action at a date, from a workflow.** A system transition can propose the action itself. Its
title, justification and parameters are rendered (sandboxed Jinja) with the item's `fields` and the
`work_item`; `not_before` waits for a date read from a field the workflow declares as a date:

```yaml
metadata:
  inputs:
    type: object
    properties:
      upn: { type: string }
      start_date: { type: string, format: date }      # a date: midnight UTC; a date-time keeps its zone
transitions:
  - id: t-accounts
    from: planned
    to: accounts_ready
    by: platform                                      # an actor of type `system`
    action:
      kind: onboarding.accounts
      title: "Accounts for {{ fields.upn }}"
      params: { upn: "{{ fields.upn }}" }
      effects:
        - effect: connector.call
          with: { connector: entra-acme, operation: create_user,
                  arguments: { upn: "{{ params.upn }}", display_name: "{{ params.upn }}" } }
      not_before: fields.start_date - 10d             # d, h or m; + or -
    on_fail: { to: planned, max_attempts: 2, escalate_to: needs_review }
    on_reject: needs_review
```

- **The date moves, the timer follows.** `PATCH /work-items/{id}` with `{"fields": {...}}` replaces
  those fields (`null` removes one), validated by the item's own workflow, and tells its
  interpreter: a later date re-arms the timer, a date already past starts the action at once. A
  field not filled yet means waiting for it — no date, no action. A paused item does not start its
  action; it starts it when resumed.
- **Who approves.** When every operation the action calls — its compensations included — is
  `allowed` for the project and the workflow asks for no `approval`, the policy decides: the action
  is born approved (`by: policy`) and runs. Otherwise a person decides it in **Approvals**, like any
  other. A workflow can add an approval, never remove one. An extension effect declares what it needs
  (`declare_effect(name, fn, policy="allowed")`; `approval` by default).
- **Whose account.** A service that answers a person only (X, LinkedIn: a connector that declares `user_consent` or
  `user_exchange` and not `service`) is called as the person whose approval releases the action
  ([ADR 0385](adr/0385-an-action-on-a-service-that-answers-a-person-only-is-made-as-its-approver.md)). The
  action's page says so before the decision; without a connected account the approval is refused
  (`409 account_not_connected`) and nothing is decided: `accounts` names every account to connect, each with a
  link that comes back to the action once the account is connected. A person decides such an action
  even when the operation is `allowed`.
- **When it leaves.** As soon as it is approved, or at the date its approver chooses (`send_at`, at most 90 days
  ahead; [ADR 0398](adr/0398-an-approver-may-choose-when-the-action-leaves.md)): they read and approve today what goes
  out next week. Until then nothing is sent, and an approver may still reject it; stopping the work item stops it,
  pausing it holds it. `not_before` is something else: it delays the proposal, so the approval falls on that day.
- **What follows.** The transition passes when its action **succeeded** (`action_succeeded`, an
  implicit guarantee). Rejected, it follows `on_reject` when there is one; failed — compensated —,
  rejected without `on_reject`, or impossible to propose (a missing field, a forbidden operation),
  it follows `on_fail`, which such a transition must declare: without it the item would propose the
  same action forever. An unknown effect is refused when the workflow is **published**.
- **How the item learns.** The action runs in its own `ActionWorkflow`; when it settles, it signals
  the interpreter that proposed it (`action_settled`), and a rejection does too. The item also
  re-reads the action every six hours, in case a signal was lost.

#### Deploy with Argo CD

A system transition deploys with the effect `gitops.sync`
([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)). No agent takes part:

1. **The plan.** When the action is proposed, the platform asks Argo CD to read git again, then reads each
   application and what a sync would change.
2. **The approval.** The action's page shows, per application, the revision that runs, the one that would, and what
   is created, updated and deleted. Reject it and nothing happens.
3. **The sync.** The platform syncs each application to the revision in the plan. A commit pushed while the
   approval waited is not deployed.
4. **The result.** `applications_healthy` waits until each application runs that revision and is healthy. If the
   sync fails, or an application is neither there nor moving after ten minutes, the work item takes `on_fail`.
   Nothing is rolled back on its own.
5. **The ticket.** When the work item then ends, its issue is closed in the tracker with a comment that says so.

What it needs, once:

- An organisation administrator installs the plugin `gitops-argocd` and fills in the Argo CD address, the token of
  a dedicated account and the Argo CD projects it may touch.
- On the connector's page, `get_application` and `plan_sync` are **allowed**: the platform reads on its own only
  what the policy allows. `refresh_application` too, or the plan may miss a commit of the last minutes, and says so.
  `sync_application` asks for an approval: that is its floor.
- The connector is available to the project.
- The project names its applications in `delivery.gitops.apps`, or the workflow does in `with.applications`.

In the console, open the workflow's map, select the transition and fill in **Deploy with Argo CD**. The YAML it
writes is in [the workflow reference](site/reference/workflow-yaml.md#deploy-with-argo-cd). An application under
automated sync can be deployed this way too, but Argo CD then takes no revision: the plan says it is not pinned.

Deploying comes after the merge, not with it: an image is built, then its tag is committed where Argo CD reads. Put
a state where a person says *ready* before the deployment, as `dev-feature` does (`integrated`, then `releasing`), or
the plan finds nothing to change.

**A task, with its proof.** Some steps are gestures a person makes — handing over a badge,
unpacking a laptop. A human transition can be a **task**: what to do, a form whose properties are
fields of the item, and a sentence the person attests.

```yaml
  - id: t-badge
    from: badge_due
    to: badge_handed
    by: front_desk                                    # an actor of type `human`
    task:
      title: Hand the badge over
      instructions: In person, then tap it on the reader.
      form:
        type: object
        required: [badge_uid]
        properties: { badge_uid: { type: string, minLength: 8 } }
      attest: I handed the badge to its holder in person
```

The item page shows the form; **done** stays closed until every required field is filled and the
sentence is attested. The form starts from the item's fields of the same name
([ADR 0308](adr/0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md) §7): a proof an
executor already wrote on the item (`fields.proof`, for a form property `proof`) is in the form, and the person
reads it, changes it if they must, and approves. The API serves them with the open task, as
`pending_request.payload.defaults` (only the form's properties that hold a value, read when the request is
served); the stored request does not change, and the values sent with `complete` are what the person
approved. `POST /work-items/{id}/decisions` with `{"kind": "complete", "values": {...},
"attested": true}` accepts only what the form describes, refuses a missing or malformed field (`422`,
with its path) and a missing attestation, and writes the values into the item's **fields** — checked
again by `metadata.inputs`, which keeps the last word. The next action reads them:
`params: { uid: "{{ fields.badge_uid }}" }`. The decision keeps the values and the attested sentence
as it was shown, and the timeline tells it: that is the proof. A task that cannot be done is sent
back with its reason (`reject`). The validator wants a `human` actor, an object form, and every
form property declared in `metadata.inputs`.

**Several ways out of one wait.** A wait state may declare several human transitions — award, or
close without an award (ADR 0320). The request offers every one its actor carries whose `when` holds,
in the order the workflow declares them, each with its own form and attestation (`payload.choices`): the item page
lets the person pick one, and the decision names it (`"transition_id": "t-no-award-buyer"`). A
decision that names none takes the first, as before; a send-back (`reject`) follows the first's
`on_reject`. A work item that was already waiting when the platform was upgraded to 0.32.10 keeps
its single request.

**A tool under approval becomes an action.** A run sees an `approval` operation like any tool,
its description saying it needs a human approval. Calling it reaches **nothing**: it proposes a
governed action in the agent's name (`agent:<slug>`, origin `tool`), returns its id and the
console path where it is decided, and counts against the run's `tool_calls_per_run` — an agent
in a loop does not fill the box. The agent's **owner** does not approve its agent's writes.
A job step (ADR 0056) has no registry agent: what it proposes is in the name of the workflow actor
that runs it (`job:<actor>`, "the job step <actor>" in the console). No person owns a job — its
command and its `tools:` are the workflow's, reviewed with it —, so nobody is kept out of deciding.

**Approvals** (top bar) lists what waits across the organisation's projects
(`GET /orgs/{org}/actions?status=pending_approval`); a project's **actions** tab lists its actions,
and each one shows its parameters, effects and their compensations, its decisions — who, when, how
long after signing in — and the journal, key by key.

## 5. Let a ticket run

Label a ticket `agent-ready` in your tracker (or create it in Tranibor with
`tracker: internal`). A tracker without labels (ServiceNow) starts its items by a project's start rule
instead, such as `item_type: incident` with `states: [New]`. The platform starts one workflow per ticket, with a deterministic id —
so a webhook delivered twice starts nothing twice. If a webhook is lost, a reconciliation
pass every 60 seconds catches up.

A project's work items are also a list: **List** on the board opens `/p/<slug>/items`, a table of keys,
titles, workflows, states, holders, runs, durations and costs, searchable and sortable, where ticked work
items are paused, resumed or stopped (stop asks a reason). The list reads 1000 work items at a time, as the
board does; **Next** on its last page reads the next ones. **Runs** opens `/p/<slug>/runs`, every run of the
project newest first with its work item, step, agent, status, duration, cost and model, narrowed by status
(`GET /projects/{id}/runs`, paged by the server); ticked runs in flight are stopped with a reason. **New work
item** in the list opens its own page, `/p/<slug>/items/new`, with the same form as the board's drawer.

You can also file a work item yourself. On a project's board, **New work item** opens a drawer: the workflow, the inputs that workflow declares, a title, a description, a size and an optional budget (which only tightens the workflow's). MCP does the same with `create_work_item`. With
an internal tracker (or none) the platform mints the key. With GitHub, Jira, Azure Boards, ServiceNow, GitLab or [your own tool](integrations.md#your-own-ticketing-tool-as-the-board-adr-0378) it creates
the issue there first (Azure Boards: a work item, tagged; ServiceNow: an incident, once per text, by its `correlation_id`, and without labels), labelled `source:tranibor` and never `agent-ready`, and records the work
item under the issue's key, with its creation inputs, workflow and budget (ADR 0059). The tracker's
credentials need the right to create issues (GitHub App: *Issues: read and write*; Jira: create
issue on the project; Azure Boards: *Create work items* on the project; ServiceNow: `itil`, which creates incidents; GitLab: `api` scope; a tool of your own: whatever its token allows). If the tracker refuses, you get a 502 and nothing is created.

A `/tranibor approve`, `reject`, `answer` or `scope` comment on a routed ticket does nothing to the
workflow: a decision stays in the console, after a fresh sign-in. Tranibor replies on the ticket with a
link to the inbox and records a `tracker.command.redirected` audit entry (ADR 0102).

`/tranibor pause`, `resume` and `stop` are honoured from a comment on two forges, and only for a **verified**
linked account (owner decision of 2026-12-10, [ADR 0161](adr/0161-a-member-links-their-forge-accounts.md),
amendment of 2026-12-10):

- **GitHub** (github.com and GitHub Enterprise Server): an issue or pull request comment, in a delivery verified
  by its HMAC (`TRANIBOR_GITHUB_WEBHOOK_SECRET`, or the secret of the App created from a manifest, is set). A
  GitHub Enterprise Server delivers to the same `/api/v1/webhooks/github`, signed with the same secret: whoever
  holds that secret can sign for every GitHub instance, so give it only to the instances you trust as much as
  github.com.
- **GitLab** (gitlab.com and self-managed): a note on an issue, in a delivery whose secret token is GitLab's
  own, `TRANIBOR_GITLAB_WEBHOOK_SECRET` (the chart's `gitlab-webhook-secret` entry of the API secret; with an
  ExternalSecret, `tranibor-api.externalSecrets.gitlabWebhookSecret: true` once the vault holds it). The
  endpoint still accepts the shared `TRANIBOR_GENERIC_WEBHOOK_SECRET` for every other event, but a note
  delivered under it never runs a command: the shared secret is also held by Alertmanager, Jira, Azure and
  ServiceNow, and whoever holds it could write any GitLab user id. GitLab sends the token in clear and does
  not sign the body, so this token is as strong as the transport and the people who configure the webhooks.

The comment's author is matched by the forge instance the comment was written on (the repository's or the
project's page, its relative URL root included) **and** their numeric user id there, never by a login: the same
id on another instance of the same forge, or on github.com, is another person. The link must be **verified**:
made by the member signing in to the forge from **My account**. A link an administrator only declared (by login,
or by numeric user id) never runs a command, whatever the forge: Tranibor answers on the ticket that the link is
declared and not verified, and how its member verifies it, without naming the member, and records a
`tracker.command.refused` audit entry (`reason: link_not_verified`, the forge, its instance, the numeric id and
the member's id). A verified link runs the command with that member's own rights (a developer or above); it is
audited as `workitem.pause`, `workitem.resume` or `workitem.stop` on the channel `tracker`, and Tranibor confirms
on the ticket. A renamed account inherits nothing.

Everything else gets the console link, with a note on how to link an account, and a
`tracker.command.redirected` audit entry whose `reason` says why: `not_signed` (an unsigned delivery, or a GitLab
note under the shared secret), `no_identity` (no numeric id, or no instance the platform recognises),
`not_linked` (no member's link names that account on that instance). Jira, Azure Boards and ServiceNow comments
are never honoured: a display name or a username is not a stable identity. **Forgejo** comments do not reach the
platform today: a tracker plugin's `tracker_parse_event` hands over an event's kind and item key, never a comment
or its author, so a Forgejo link runs no comment command. A reply that cannot be posted never fails the webhook.

Moving a card on the tracker board (GitHub Projects, Jira) does not move the work item: the board
follows Tranibor, not the reverse (ADR 0102). Move a work item from the console.

```bash
tranibor items list billing-api
tranibor runs tail <run-id>        # live ACP log over SSE
```

### My AI accounts

Where the deployment serves it ([Deployment](deployment.md), `global.lentSubscriptions`), **My account**, **My AI
accounts** connects your own Claude subscription to your own runs ([ADR 0303](adr/0303-a-person-chooses-where-the-subscription-they-lent-serves.md)):

1. On your machine, run `claude setup-token` and sign in: it prints a token that lasts a year.
2. Paste it and press **Connect**. It is sealed, never shown again, and used for nobody else's runs. **Withdraw** takes
   it back; **Replace** puts a new one in its place. The page then checks once that it works, which can take a minute.
3. Say what it is for: **My personal space only**, **My personal space and the projects I choose**, or **All my runs**. A
   run is yours in your personal space, and in a project when you took charge of its work item. The last two need an
   organisation administrator to have allowed it, in **Administration**, **Personal AI accounts**. A project that masks
   secrets or personal data is named there when your account does not serve it.
4. Say what you keep for yourself: **Keep for myself**, a part of the plan your runs leave alone. At 20 %, once a window
   of your plan is 80 % used, by your runs or by you elsewhere, your next runs use the organisation's model until that
   window is reset. A run that has started goes on.
5. Say what follows when it stops answering (its limit is reached, or the token expired): **Stop and ask me**, or
   **Continue on the organisation's model**, which spends the organisation's budget. The page shows the last stop.
6. Tick **Also answer my questions in Ask** to have it answer your discussions too
   ([ADR 0307](adr/0307-ask-answers-a-person-on-the-ai-account-they-lent.md)). It does in your personal space, and in the projects
   step 3 lets it serve, when the discussion's model is a Claude one. An answer takes a few seconds more to start. A
   message with an image, a discussion on another model, and any message once your reserve is reached are answered by
   your organisation's models, as before. The details of an answer say **Answered on** your own AI account when it was.

Under the account's name the page shows how full your plan is: one bar for each window Claude names (five hours, a week,
a week of one model family), when it is reset, and when Claude last said so, which is when it answers a run or a check. **Check** asks it for one
word, on its smallest model ([ADR 0306](adr/0306-a-person-asks-whether-the-account-they-lent-answers.md)): the page then
says that your token works, that Claude refused it, or that your plan is at its limit. It uses a very small part of your
plan and may open your five-hour window, so nothing does it for you. Below it are your
runs and your answers in Ask on the account over the last seven days, and their tokens. Claude does not tell the type of your plan (Pro, Max,
Ultra) to this kind of token. Nobody else sees this page.

Your subscription is used through Claude Code only. When a step and its agent name no backend, it runs on `claude-code`
for you even if the project's default is another, provided the project allows it ([ADR 0305](adr/0305-a-step-that-names-no-backend-runs-on-the-cli-its-owner-s-subscription-needs.md)).
A step that names another backend, or a project that allows others only, stays on the organisation's model.

The choice applies to the runs and answers that start from then on. A run that used your subscription shows `platform` and
`subscription` beside its credential; one that did not says why in its `placement.decided` line.
Your runs call Claude directly, with no masking. In Ask the platform masks what your organisation masks (secrets,
personal data) before it hands anything to Claude. When your account does not answer in Ask, the discussion says so; with
**Continue on the organisation's model** the organisation's model answers instead, unless part of an answer was already
shown.

### Linked accounts

A member links their own accounts on code forges (ADR 0161): **My account**, **Linked forge accounts**, **Link**
next to a forge their organisation configured. The browser signs in at the forge (OAuth 2.0, authorization
code with PKCE, a scope that only reads the user: `read:user` on GitHub and Forgejo, `read_user` on GitLab)
and comes back with the account recorded as **Verified**: the forge's numeric user id, its login and its
profile address. The platform keeps no token. An organisation administrator configures each forge as a
connector of the **Member accounts** capability (`github-oauth`, `gitlab-oauth` for gitlab.com or a
self-managed instance, `forgejo-oauth`): its address, the OAuth application's client id and secret (sealed),
and its hosts in the egress allowlist; the setup procedures say what to register at each forge, with the
callback address `<api_url>/api/v1/auth/linked-accounts/callback`.

The lists are paged by the server (ADR 0206): `GET /orgs/{org}/members/{user_id}/linked-accounts` answers `{items,
meta}`, ordered by forge then instance, and the member's page shows **More** when there are further accounts.
`GET /orgs/{org}/members/{user_id}/tracker-identities` stays an array, one row at most (a member has one GitHub
link).

An administrator still declares a member's account on the member's page (**Administration**, **Members**, the
member's row; `POST /orgs/{org}/members/{user_id}/linked-accounts`) by its **login** alone (ADR 0245): the account
is looked up on the **Forge** chosen in the form that **Declare an account** opens (github.com, gitlab.com, or a
self-hosted GitHub Enterprise Server, GitLab or Forgejo with its **Instance** address), and the platform records the numeric id the forge's public profile answers, read without a token
under the organisation's egress allowlist (an unknown login is refused). The forge's API host (`api.github.com`
for github.com, the instance itself otherwise) must be open there: when it is not, the API answers the governed
"add"'s 409 `egress_required` and the console opens the network panel, where an administrator opens the host and
the declaration goes on (`allow_egress`), and anyone else sees who decides and files a request (OR-1204-17).
What a link does (the form links to the user documentation, which says it): once **verified**, a `/tranibor pause|resume|stop` comment from that account
on github.com, a GitHub Enterprise Server or GitLab runs with the member's rights (see "Work items" above), and
an issue assigned to it offers the work item to the member; a declared link does neither. Forgejo comments do not
reach the platform, so a Forgejo link runs no comment command.

A forge that hides its profiles from anonymous readers (GitHub Enterprise Server in private mode, a GitLab whose
restricted visibility levels include Public) answers the lookup 401 or 403: the API answers 422 with the code
`forge_private`, and the console says the three ways out (#2709). The administrator types the account's numeric
**User id** next to the login (an optional field, shown for a self-hosted forge and after a refused lookup;
`external_id` in the API), which reaches no forge: on
GitHub and GitHub Enterprise Server it is the `id` of `<api>/users/<login>` (`https://api.github.com/users/<login>`,
or `<instance>/api/v3/users/<login>` read while signed in), on GitLab the **User ID** of the profile page (or
`<instance>/api/v4/users?username=<login>`), on Forgejo the `id` of `<instance>/api/v1/users/<login>`. Or the
instance's **Member accounts** connector carries an optional, sealed `lookup_token`: a read-only token of the
forge (`read:user` on GitHub and Forgejo, `read_user` on GitLab) that the lookup sends as a bearer to that
instance only (same provider and address), so a login is read there; a token the forge refuses is the same
`forge_private` refusal, naming the connector. Or the member links the account from **My account** through the
forge's own sign-in, which an SSO the forge itself runs (SAML or OIDC to GitLab, GHES with SAML) does not stand
in the way of.

A forge behind an **authenticating proxy** (an identity-aware proxy, oauth2-proxy, a corporate SSO gateway in front
of the forge) is not supported for now: the platform's server-side calls cannot get through it, so neither a
lookup nor a member's sign-in (whose code exchange and user read are server to server) can reach the forge. The
lookup recognises it by a redirect or an HTML page where JSON was asked, and answers 422 `forge_behind_proxy`; the
administrator can still declare the account by its numeric user id, which stays **Declared**, not verified. An
account declared by id is shown as **Declared**, not verified, until the member links it themself. One forge account belongs to one member of an organisation, whichever way it was
linked. A declared link, github.com's included (and the links the S66-41 migration copied from the former
tracker identities, which are declared), runs no comment command (owner decision of 2026-12-10):
its member links the account from **My account** to verify it. A verified link also makes the member the one a work item
is **offered** to when its tracker assigns the issue to that forge account (GitHub, GitLab, a Forgejo tracker
plugin; [ADR 0247](adr/0247-a-work-item-has-a-responsible-person.md) §8): matched by the numeric id on the same
instance, never by login, the first assignee in the tracker's order who may hold the item. A declared link
offers nothing until its member proves it, and the offer is never an acceptance: the member accepts it
themself. A later assignee change in the tracker moves or withdraws the tracker's own offer; once someone
accepted the item, or someone else offered it, the change is listed in the project's **Received events** as
"assignee change not applied" and the holder stays. Jira and Azure Boards assignees offer nothing: those
trackers have no linked account. The routes of S47-14
(`/orgs/{org}/members/{user_id}/tracker-identities/github`) still answer, deprecated: they read and write the
member's github.com link.

### The members list

`GET /orgs/{org}/members` answers `{items, meta}` (ADR 0206): one row per membership, ordered by e-mail so one
person's rows are neighbours, `?project=<slug>` for that project's, `?q=` for a part of the e-mail, `?limit=` (1 to 200, 50
by default) and `?cursor=`. What a project reader may see is filtered in the query, so a page is full. Each row also
names the person (`display_name`, `given_name`, `family_name`, the identity provider's claims at the last sign-in) and,
for a caller who manages the members only, `last_login_at` and `active` (signed in at least once; `null` for anyone
else, as on a profile, ADR 0162).

**Administration**, **Members** (OR-1204-14) is a read-only table (ADR 0265): ID, last name, first name, e-mail,
organisation role, last sign-in and status (**Active**, or **Invited** for a person who never signed in), with search,
sortable columns and pages. It reads every page of the API before drawing the table, so a person whose memberships
straddle two pages is one row. A row opens the member's page, which holds what the list no longer does: the
organisation role (changed once confirmed), the projects, the groups, the status and the linked forge accounts. Its menu
holds two gestures, each confirmed: **End all their sessions** (with a reason; the person may sign in again) and **Remove
from the organisation**, which takes their role in the organisation and in every project, ends their sessions and deletes
their API tokens, at once (OR-1222-member-leaves, OR-1224-leaver-tokens). The tokens go with the person's last membership of
the organisation, whatever ended it (this page, the API, the identity provider, provisioning), and do not come back with
them; a person still in another organisation keeps the tokens that are not tied to this one. Over the API, `DELETE /orgs/{org}/members/{user_id}` removes the organisation's role only,
`?project=<slug>` one project's, and `?everywhere=true` does what the page does. A person whose identity provider still
gives them a role is a member again at their next sign-in: the confirmation says so. The page's audit log shows the last
events and links to all of them (`/admin/audit?person=<id>`: what the person did, and what was done to them).
**Invite a member** opens `/admin/members/new`. A project's **Members** page still reads 50
at a time and shows **More**.

**Naming a project, a group or a person** (OR-1213-01) is the same gesture in every form: type a few letters of the name
or the slug (of the name or the e-mail for a person) and pick in the list, with the mouse or the arrow keys and Enter. A field that takes
several keeps each as a chip; a comma, Enter or leaving the field keeps what is typed, Backspace in an empty field removes
the last one. People are searched on the server, which answers its first 200 matches. A group the organisation does not
list is accepted as typed, with a notice, since the identity provider may send it. **Project groups** of a connector's
operation are not groups of people: they are what a project's configuration declares (`config.groups`), and the list says
which projects declare each.

### A member's profile

Each member has a page (ADR 0162): **Administration**, **Members**, then the member's address, or **My
account**, **View my profile** (`GET /orgs/{org}/members/{user_id}/profile`). Every member of the
organisation sees a colleague's card: their photo or initials, given and family name, job title, department,
address, status, organisation and project roles, and groups with where each comes from (internal, SCIM, the
identity provider; the groups received at sign-in are counted, and listed on demand). An organisation
administrator, and the person themself, also see how the account came
(identity provider sign-in, provisioned, added by an administrator), the last sign-in, the open sessions, and
their work in the team projects the reader sees: the human requests waiting on them (addressed to them, or to a
group they are in), their recent decisions, the runs of the work items they started, and what their assistant
conversations and tasks cost this month. The removal from the organisation is in the menu next to the
person's name; the audit log is folded. An administrator alone sees their API tokens count and the audit
events that name them, and the page of someone who left the organisation.

The names, job title and department come from the identity provider at each sign-in: the claims `given_name`,
`family_name`, `job_title` (or `jobTitle`) and `department`; a tenant's own provider may name other job title
and department claims. A photo is one the person uploads on **My account** (PNG, JPEG or WebP, at most 2 MiB,
32 to 4096 pixels a side): the platform re-encodes it as a 512-pixel square without its metadata and serves it
from its own address, to the members of an organisation the person belongs to. A `picture` claim from the
provider is never fetched.

### What is recorded of your own use, and who sees it

Opening or deleting a discussion, stopping its answer, changing its model, and correcting, erasing or exporting
what an assistant remembers of you each leave one line in the audit log: that it happened and to which
discussion or assistant, never a word of it. Renaming a discussion and sending a message leave none. An
administrator of your organisation sees that the gesture happened, by "a member"; only you see that it was you.
The limits of that are in [Security](security.md#what-is-recorded-of-personal-use-and-who-sees-it-adr-0359).

Administrators can read team totals of the discussions, never a person's:
`GET /api/v1/orgs/{org}/assistant-usage?by=group` (or `project`), `months=3`. A cell about fewer than five
people is withheld. There is no console page for it yet.

### Usage by month

**Administration → Usage** shows an organisation's administrators the month so far, the last finished one, every month
in a table, and one month in detail; **Download CSV** exports the period on screen. A platform administrator has a
second tab, **Every organisation**. The page reads the two routes below.

`GET /orgs/{org}/usage?months=12` (1 to 36 months, the current one last) tells an organisation's administrators how
many people were active in each UTC month and how many agents worked at the same instant at the peak
([ADR 0383](adr/0383-an-organisation-s-usage-is-recorded-by-month-and-a-finished-month-is-closed.md)).
`GET /platform/usage` gives a platform administrator the same report for every organisation. `/usage.csv` on either
exports one line per month (`;` as separator). They hold counts only: no name, no address.

```bash
curl -s -H "Authorization: Bearer $TRANIBOR_TOKEN" "$TRANIBOR_URL/api/v1/orgs/acme/usage?months=3" \
  | jq '.months[] | {month, state, people: .figures.active_people, peak: .figures.peak_agents}'
```

- **Active people** wrote to an assistant or started work at least once in the month: a message, a work item they
  created, launched or replayed, a code session. Reading, approving, deciding and signing in do not count, nor do
  service accounts, schedules, triggers and automations. Each person counts once.
- **By door** says through what: `console`, `embed` (an assistant embedded in another site), `cli`, `editor`,
  `code_session`, `api` (a personal token), `mcp` and `app` (an app a partner ships). A person who used two is in both,
  so the doors do not add up to the total. The people of apps are the partner's customers: they are shown at their door
  and are not among the active people, unless they were also active by another one. A message written in a chat channel
  is not counted: the platform does not know who wrote it.
- **`app_people`** counts those people of apps apart: who opened an app, or did something in it, in the month. Whether
  they count for a licence is not decided by these figures, which give both numbers.
- **By department** names only the departments of five active people or more. The others are one `other` line, which
  is withheld (`other_withheld`) when it is itself under five.
- **`peak_agents`** is the most agents that held a runner slot at the same instant, and `peak_agents_at` when it was
  first reached; `agent_hours` is the time they held it. `job` steps and decision steps are no agents. The time a run
  waited for a person's answer is included, because it is not recorded apart: `resumed_runs` says how many runs are
  concerned, and at zero the two figures are exact.
- **`work`** is the work items delivered, declined and cancelled by where they came from, as on
  [a project's health](adr/0347-a-project-s-health-is-measured-week-by-week-by-the-platform.md), and **`spend_usd`** what
  models cost.

### What each customer of an app uses and costs

The list of customers (**Administration → Apps**) shows who came and what each cost in the current month, and marks a
customer whose app nobody opened for 14 days. A customer's page adds the six months before. **Download the month
(CSV)**, or `GET /orgs/{org}/app-usage?month=2026-12`, gives one line per customer (`;` as separator): the people who
came, the decisions taken, the work items opened (by a person, a phone, a mailbox, a schedule or otherwise), the model
cost in the organisation's display currency, the agent run minutes and the messages phones sent. An organisation
administrator reads them for every customer, without a role on any: counts and sums, never a title or a text.

- A figure is computed when it is read and says `as_of` when: a cost can be booked after its month ended. Nothing is
  frozen, so what is purged, erased or deleted later leaves the figures.
- A customer removed since is not in the file, and what only its project cost is nobody's line.
- The people of a month older than the retention of names (25 months by default) are left empty, not zero. A person
  invited by several customers is counted for those whose app a session of theirs was open on that month, and for all
  of theirs when no session says which.

A month's `state` is `open` (the current one), `closing` (over, still computed for two days), `closed` (final: no
purge or deletion changes it) or `unknown`: it ended before the platform recorded activity, and it has no `figures`.
Do not read `unknown` as zero. `people_partial` marks the month in which the recording began.

### Work items on a schedule

A project can open work items by itself (S38-11):

```yaml
schedules:
  - name: weekly
    cron: "0 6 * * mon"          # five fields
    time_zone: Europe/Paris      # optional, IANA; the cron is read in it, in UTC without one
    title: Weekly campaign
    fields: { symbols: [SPY.US, QQQ.US], start: "2018-01-01", oos_start: "2024-01-01", end: "{window}" }
    workflow: campaign           # optional; the project's routing otherwise
    labels: [research]           # optional, beside `schedule:weekly`; `agent-ready` is refused
    body: "Campaign of {window}" # optional, Markdown
    skip_while_open: true        # optional: nothing new while the last one is still open
```

The reconciliation pass opens the work item of the current window, keyed by the window
(`RESEARCH-weekly-20261019T0600Z`), then starts it. Two passes in the same window find the key and
open nothing more. `{window}` in a text field becomes the window's date. A window missed by more than an
hour — the workers were down — is skipped, not run late, and the project's received events say so (`missed`,
with the latest window skipped), for a schedule that has fired at least once. A cron is read in the schedule's
`time_zone`, or in UTC without one (a local hour then moves with daylight saving time). In a zone, a cron that names
hours of the day runs a time the clock jumps over at the next minute that exists, and a time shown twice the first
time only. A cron whose hours are every hour (`*`, `0-23`) follows elapsed time instead: it runs through both passes
of the repeated hour and makes up nothing for the skipped one. The key stays in UTC; the title, `{window}` and the missed window are said
in the zone. An unknown zone is refused when the project is saved. With the reconciliation loop off
(`reconcile_interval_seconds: 0`), nothing fires. Fields the workflow refuses are logged and the
pass reports the schedule under `refused`; the other schedules still fire.

With an external tracker (GitHub, Jira, GitLab, a plugin's) the issue is created there, through the project's own
tracker connector, and the work item carries the issue's key; no other credential is needed. The window is kept on
the project's received events. If the tracker never confirms the creation (a timeout, a 5xx), the event is
`schedule.filing` and says to look in the tracker: the window is not opened twice, so open the work item by hand if
the issue is not there. A clear refusal (a wrong token, a refused field) is tried again until the hour ends.
With `skip_while_open`, a window that finds an earlier work item of the schedule still open is recorded
`already_open` and opens nothing.

### Who is responsible for a new work item

A work item may name a responsible person beside its initiator ([ADR 0247](adr/0247-a-work-item-has-a-responsible-person.md)
§7). The door it comes through decides, once, at birth:

- the console, the API and the MCP door take `responsible`: `me` (you: accepted from your own session, only
  offered from a token or the MCP door) or a member's e-mail (offered to them); nothing leaves it to the
  project's rule. An
  address that names nobody who may hold the item is refused (`422 cannot_hold`) and nothing is created;
- a launch or an event proposal you confirm makes you responsible, accepted;
- an HTTP trigger's `responsible` offers it (below);
- in a personal space, its owner's own session holds what it creates; a token, a schedule or a trigger offers
  nothing.

Every other door leaves it to the project's rule, and `initiated_by` is untouched.

**The project's rule** ([ADR 0403](adr/0403-an-open-work-item-always-has-a-responsible-person.md)) names someone whenever nobody
is named: at birth, after a refusal, a release or a departure, and for the items already open (within ten minutes).
It only **offers**: accepting stays that person's own gesture, and anyone else who may hold the item may still take
charge of it. Each project sets it in its settings, under **People**, or in its configuration:

```yaml
responsibility:
  tech_lead: ada@example.org       # optional; else the longest-standing project owner, else an administrator
  rule: tech_lead                  # or maintainers_in_turn: the owners and approvers, fewest open items first
  accept_within_hours: 24          # 1 to 720; then the item is offered to the tech lead
  standing_acceptance: maintainers # whose items a person may accept in advance: none, mine, maintainers, members
```

These are the defaults, `tech_lead` aside: a project that sets nothing follows them. The tech lead cannot refuse
an item nor release one they are only offered (`409 tech_lead_answers`): they hand it over or assign it. A personal
space's items are its owner's and follow no rule.

**Accepting in advance** ([ADR 0404](adr/0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md)). A maintainer may agree once, in **My account**
under **Accept in advance**, to accept what is offered to them later: for one project or all those they maintain,
for the items they, a maintainer or any member opened, up to a number of open items (10, at most 50) and for 90
days at most. They end it there at once. Only an item *a person* opened is accepted: one from a tracker, a
trigger, a schedule, a finding, another agent or an app waits for them, and so does one whose workflow excludes its
responsible person from an approval. The project's `standing_acceptance` narrows it, `none` turns it off.

An item accepted this way uses the person's lent subscription when they or a maintainer opened it. It uses neither
their rights nor their runner: the run keeps its initiator's rights, and a project whose policy *requires* a
person's runner answers `accepted_in_advance` until they accept the item themself on its page. The routes are
`GET` and `POST /me/standing-acceptances?org=` and `DELETE /me/standing-acceptances/{agreement_id}?org=`; giving
and ending take the person's own session, never a token.

**Accepting through your assistant** ([ADR 0405](adr/0405-a-person-s-own-token-may-accept-what-they-are-offered-and-lends-their-subscription-only.md)). Where the deployment allows it, an assistant connected
to the MCP door accepts a work item offered to you with `accept_work_item`, when you ask it to. It lends your
subscription and nothing else; the item page says so and offers **Accept it myself**, which lends the rest.

### A work item's size

A work item's size (`S`, `M`, `L`, `XL`) is given at its birth or by the step that specifies it. The platform
judges each later step by it: the diff bound of `diff_size_max` and the stage budgets. When a person accepts a
change over the bound (an agent asks to "raise the cap for this ticket"), they change the size
([ADR 0337](adr/0337-a-person-may-change-a-work-item-s-size-after-its-birth.md)):

- `PATCH /work-items/{id}` with `{"size": "XL"}`, with `item:control`; audited as `workitem.size` with `before`
  and `after`, and only when it changes;
- or the MCP door's `update_work_item` with `size`, which calls the same route as the person.

Nothing is re-judged in place: the parked step takes the new bound when it is replayed (`rerun_stage`, or the
replay of its abandon request). A later specification that outputs a size overrides it.

### What a step is told of the work beside it

Several work items of a project run at once. A step that works on a repository is told of the others that may change
the same files ([ADR 0390](adr/0390-a-work-item-s-agents-are-told-of-the-work-beside-it-and-do-not-write-to-one-another.md)):
the work items of the project in progress whose scope (`allowed_paths`) meets its own, with their key, title, state, the
shared paths and their pull request. They are in the run's context, under its related items. A work item whose
scope is not declared yet is told of every declared one, so that its plan can go around them.

It is told too of what merged beside it: the work items whose pull request merged after its own work item's first run
and changed files of its scope, with those files, since its plan or its branch may predate them. The files are those of
the forge's diff at that work item's last step, not what an agent declared. Nothing is sent to an agent at work: its
next step reads it.

- At most ten of each are told. Of the work in progress, those that share more than Markdown files first, then the latest.
- A [marked](adr/0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) work item is never told to another, nor is
  one that has not started, or whose scope is the whole repository (`**`): it says nothing of what it changes.
- It informs only: nothing waits because two scopes meet. To make a work item wait, use `blocked_by` (below).
- Agents do not write to one another. What one finds for another work item is a finding.

### A work item that waits for others

A work item may wait for other work items ([ADR 0308](adr/0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md)
§1), of its project or of another project of the organisation
([ADR 0390](adr/0390-a-work-item-s-agents-are-told-of-the-work-beside-it-and-do-not-write-to-one-another.md) §2), named by key
(`BILLING-API-12`) or by id:

- at birth, `blocked_by` on `POST /projects/{id}/work-items` or on the MCP door's `create_work_item`;
- later, `PATCH /work-items/{id}` with `{"blocked_by": [...]}`, which replaces the list (`[]` clears it) and is
  audited as `workitem.blocked_by`; `fields`, `blocked_by` and `size` may be sent together or alone;
- from a workflow, the internal tracker's `link(a, b, "blocks")`, which records that `b` waits for `a`, both of the
  same project. An external tracker (GitHub, Jira, GitLab…) keeps its own links: they are not imported.

A reference that names no work item, the work item itself, or a work item that already waits for it, directly or
through others whatever their project, is refused with `422`, and nothing is created or changed. For another project:

- you must be able to read it: a work item you may not read answers as an unknown one;
- a key that several other projects hold is refused with their names: use the id;
- a confidential project's work items, and a personal space's, are waited for only within them. When a project becomes
  confidential or is erased, the others stop waiting for its work items; a start that waited is dropped, and the
  responsible person receives the notice `dependency_abandoned`;
- anyone who may change the list may keep a work item that is already in it.

For a cycle, the message names the chain, for example
`BILLING-API-1 cannot wait for BILLING-API-3: BILLING-API-3 already waits for BILLING-API-1 (BILLING-API-3 →
BILLING-API-2 → BILLING-API-1)`. A work item waits for at most 50 others.

A work item's answer lists what it waits for in `blocked_by`, in the project's order (by the key's number):
each blocker's `id`, `tracker_key`, `project_slug`, `title` and `closed` (it ended, however it ended). Another
project's comes after, and its title is always "A work item of another project": those who read this work item may not
read that one. `blocked` is true while
one of them is still open. A redacted list entry keeps both.

**A blocked work item does not start** (ADR 0308 §2). While one of the work items it waits for is open:

- `mark_agent_ready` and `resume` (`POST /work-items/{id}/actions`) answer `409` naming them (`blocked_by` in the
  problem, with `start_when_unblocked: true`), and the start or the resume is **remembered**;
- `start: true` at birth (the default) files it **held** (`201`, no interpreter) with the start remembered.

`force: true` on the action or at birth goes past the blockers now, audited as `workitem.force`. A remembered
start shows as `start_when_unblocked: true` on the work item, is audited as `workitem.start_when_unblocked`, and
is written on its timeline. When the last of its blockers closes **as done** (a terminal state whose outcome is
`success`), the platform starts it (or resumes it, if it was paused), as the person who asked: audited under
them (`workitem.mark_agent_ready` or `workitem.resume`, `by_platform`), and its timeline says "started: KEY is
done". It happens only if that person may still control the work item. A blocker that ends otherwise (declined,
cancelled, abandoned) starts nothing: the remembered start is dropped, the timeline says why, and the work
item's responsible person (the person who asked, when nobody holds it) receives a personal notice
`dependency_abandoned`, "A work item will not start by itself". A `PATCH` that leaves no open blocker drops a
remembered start too: start it by hand. The event behind these lines is `tranibor.workitem.start_when_unblocked`.

A paused work item's answer carries `pause` (ADR 0308 §3): `reason`, `by` (the e-mail of the person who paused
it), `by_name` and `at`, read from the latest `workitem.pause` of the audit log; it is left out while the work
item is not paused, in a redacted entry, and when the audit log no longer holds the pause. The board shows it on
the card, beside the blockers still open and a **Start** button on a work item ready to start; a column reads
in the project's order, by the key's number.

### Work items opened by another system (HTTP triggers)

With `tracker: internal`, any system that can send JSON — a monitoring tool, a form, a CRM, a
ServiceNow Business Rule or Flow — can open and start a work item through a trigger (S56-01,
[ADR 0113](adr/0113-a-workflow-starts-from-a-trigger.md)):

```yaml
triggers:
  - name: incident
    title: "{/number} — {/short_description}"   # {/pointer}: what the payload holds there
    body: "Caller: {/caller/name}"
    key: /sys_id                 # optional: one work item per value
    labels: ["{/category}"]      # with `trigger:incident`, read by the routing
    fields: { number: /number, ci: /cmdb_ci }   # JSON pointers; validated by the workflow's inputs
    workflow: incident-triage    # optional; the project's routing otherwise
    responsible: ada@example.org # optional: a member the work item is offered to, never accepted
```

`responsible` offers each work item to that member ([ADR 0247](adr/0247-a-work-item-has-a-responsible-person.md)
§7). An address that names nobody who may hold the item (not a member, no `item:control`) still opens the item,
which the project's rule then gives, and the call's outcome, in the answer and in the project's received events, is
`responsible_not_offered`.

#### A trigger fed by a chat event

A trigger may name a `chat` connector of the organisation instead of being called over HTTP
([ADR 0273](adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) §15):

```yaml
triggers:
  - name: chat-review
    connector: slack-main        # no URL, no token; `responsible` and `auth` do not apply
    title: "Review requested in {/where/channel}"
    fields: { portfolio: /where/channel }   # the event's content: text, permalink, kind, source, where, ts
    workflow: review
    when: { /kind: [mention, direct_message] }
```

A verified event addressed to a member whose chat account they proved opens a work item in the project and offers
it to that member: it is never accepted for them, and nothing acts for them until they accept it. It happens only
when the member's own event rules did nothing with the event. A member who may not hold the item (not a member of
the project, no `item:control`) is offered nothing and no item is opened; an account nobody proved opens nothing.
The event's people (author, mentioned accounts) are not in what the trigger maps. The member's event journal says
`routed` (reason `trigger`) or `refused` (`cannot_hold`, `trigger_refused`); the project's received events say what
the trigger decided. The trigger list reports `connector` and no `url` for it; minting its token and firing it by
hand are refused (422), and its webhook path answers 404, because a chat event never makes an item nobody holds.
Any event that reaches an addressed member, from an author the platform has not authenticated, can start a run
in a project that declares such a trigger: declare one only where that is wanted.

Mint the trigger's token (shown once; minting again revokes the old one; needs `connector:write`),
then give the URL and the token to the other system:

```bash
curl -X POST "$API/api/v1/projects/acme:desk/triggers/incident/token" -H "Authorization: Bearer $ME"
```

```bash
curl -X POST "$API/api/v1/webhooks/triggers/acme/desk/incident" \
  -H "Authorization: Bearer chtrg_…" -H "Content-Type: application/json" \
  -d '{"sys_id": "9d38…", "number": "INC0010042", "short_description": "Payroll export fails"}'
```

The work item starts in `workflow`, or in the workflow the project's routing picks from its labels
(`trigger:<name>` and the rendered ones), or in the default. A sender that can only set a URL passes
`?token=`; `X-Tranibor-Token` works too. A replayed delivery (same `Idempotency-Key`, else, for a
GitHub-signed one, the same `X-GitHub-Delivery`, else the same body) answers `duplicate`; with `key`, a second call for the same value answers `already_open` and
starts nothing while that work item runs. A trigger with `when_open: append` answers `appended` instead and keeps the call's title and body on that work item, where the next step that starts reads them as data
([a trigger of its own](site/integrate/triggers.md#keep-what-a-second-call-says)). Once it has ended, the same value answers `reopened`: the
work item starts a new pass (see *A ticket that comes back*, below). A payload without the key, or fields the workflow refuses, answers 422 with the
reason. `GET /projects/{id}/triggers` lists them a page at a time, in the order the configuration declares them (`q` reads the name, title and workflow). `POST /projects/{id}/triggers/{name}/fire` runs the same trigger with a payload you type, to
try it before handing the URL out. With an external tracker, a trigger answers 409: use the
tracker's own webhook.

A trigger can filter and sign (S56-04, S56-05):

```yaml
    when: { /priority: ["1", "2"], /active: "true" }   # other payloads: 202, recorded `ignored`
    auth: signature     # X-Tranibor-Signature: sha256=<HMAC-SHA256 of the body>, hex or base64
```

With `auth: signature` the bearer token is refused; the HMAC key is the signing secret shown with the
token, and it changes when the token is minted again. The project's settings list its triggers beside
the received events: their URL, their workflow, whether a token exists, a button to mint it (shown
once) and a try by hand, with one field per value the trigger reads. A trigger is added, edited and deleted
there in a form; an example of the sender's message, pasted in the page and never saved, turns each JSON pointer
into a choice.

##### A GitHub webhook

A trigger with `auth: signature` also takes GitHub's own signature, so an organisation or repository webhook
(stars, discussions, issues) can call it directly:

```yaml
triggers:
  - name: star
    auth: signature
    when: { /action: "created" }   # leaves out GitHub's `ping` and the removal of a star
    title: "Star on {/repository/full_name} by {/sender/login}"
```

Mint the trigger's token, then add the webhook in GitHub: *Payload URL* is the trigger's URL (no `?token=`),
*Content type* is `application/json` (the form-encoded default is refused with 422), *Secret* is the signing
secret shown with the token, and *events* are the ones the trigger is for. `X-Hub-Signature-256` is read only
when the request carries no `X-Tranibor-Signature`. A redelivery from GitHub's console keeps its
`X-GitHub-Delivery` and answers `duplicate`. A payload over 256 KiB is refused (413). Minting the token again
changes the secret: update the webhook.

The signature covers the body only, not the headers: whoever holds a captured signed request can send it again
under another `X-GitHub-Delivery` or `Idempotency-Key`. Declare a `key` when one payload identifier must not
open a second work item while the first one runs.

### Declaring your own finding types

A trade names its own problems. A workflow declares the finding types its work items may be filed under
([ADR 0217](adr/0217-a-workflow-declares-its-own-finding-types.md)):

```yaml
metadata:
  name: warranty-claims
  version: 1
  finding_types:
    - name: duplicate-claim            # lower case, digits and hyphens, 32 characters at most
      title: Suspected duplicate claim # what the console shows
      severities: [medium, high]       # optional: the severities a finding of this type may carry
      description: The same serial number was claimed before.
```

An agent files a finding of that type like any other (`type: duplicate-claim`), and is offered it: a step of
such a workflow is told the allowed types in its input (`finding_types`), its `report_finding` tool lists them
with each declared type's title, meaning and severities, and the result shape of its prompt names them (ADR
0217, amendment of 2026-12-20). A workflow that declares none is offered the default list. The platform's types
(`security`, `docs`, `ux`) and the installed plugins' stay valid in every workflow; a type the workflow does
not declare is refused with a `422` naming the workflow and the allowed types, and publication refuses a
name declared twice or one the platform or a plugin already owns. The findings list returns the declared
title as `type_title`.

**A finding the project already has open is not filed again** (#3251). Before it opens a work item, the platform
compares the finding to the project's open work items (not closed). Two findings of the same type are the same
when they share a key: the same title (lowercased, without its `[type]` tag and punctuation, 12 characters at
least), the same dependency at the same three-part version (`name 7.18.4`, `name@7.18.4`, `name==7.18.4`) in the
title or the evidence, or the same file and rule (`path/file.py:LINE` with `rule: ID` in the evidence). A work item
no finding filed is compared by its title alone. On a match the finding is a `duplicate`: one more occurrence,
its evidence added as a comment on the open work item (`the same dependency at the same version`), no new work
item. Findings worded alike but sharing no key still go through the bag-of-words threshold
(`findings.dedupe_threshold`). A triage step reads the project's open work items (the 50 newest, never a
restricted one) among its related items, with their state and what filed them, so that `duplicate_of` can name one.

**A problem of the platform goes to the platform's project** ([ADR 0342](adr/0342-a-platform-finding-is-filed-in-the-project-the-policy-names.md)).
An agent files what it meets of the platform it runs on, not of the project (the workspace it was given, the
runner, a tool missing from the sandbox, a token refused), with `type: platform`. Where the project's policy names
a project of the same organisation, the finding is filed there instead:

```yaml
findings:
  platform_project: platform-ops
```

It is compared to that project's open work items (a repeat is one more occurrence), labelled
`found-in:<project>`, and never started by its triage. The work item it was found in gets a comment with its key.
Without the setting, with a name no project of the organisation holds, or from a restricted work item, it stays in
the project where it was found.

**A small finding waits for a digest** ([ADR 0343](adr/0343-a-small-finding-is-held-and-filed-with-others-as-one-digest.md)).
Where the policy holds a severity, a finding of that severity opens no work item: it is `held`, listed under
*Findings*, and the project's next findings are compared to it as to any other (a repeat is one more occurrence).
Once `digest_size` findings are held, one work item gathers them, labelled `finding` and `finding-digest`, with
each one's title, type, severity, origin, evidence and suggested fix in the order they were found; each held
finding then points at it. It is routed and started as a single finding's work item is.

```yaml
findings:
  hold_severities: [low]
  hold_types: [docs, tech-debt, ux, flaky-test]   # optional; empty: every type
  digest_size: 5                                  # 2 to 50, 5 by default
```

A `security` or `platform` finding is never held, nor is a finding of a restricted work item (a digest would show
its evidence to the whole project). Without `hold_severities` every finding is filed, as before.

### Hiding a workflow from discussions

By default a person's discussion may propose to start a work item of any workflow of a project where the
person may control items, and the person confirms it ([ADR 0158](adr/0158-an-assistant-may-propose-to-start-a-project-s-workflow.md),
amended). A workflow that should be started only on purpose says so in its metadata:

```yaml
metadata:
  name: payroll-run
  version: 1
  requestable: false     # optional boolean; absent means true
```

`requestable: false` removes the workflow from those generic proposals only. The console's *New work item*,
the API, triggers and the needs an administrator bound to the workflow still start it. An organisation
administrator can also restrict every discussion to bound needs with the organisation setting
`start_workflows: bound` (`person`, the default, allows generic proposals):

```bash
curl -X PATCH "$TRANIBOR_URL/api/v1/orgs/<org>" -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -H 'Content-Type: application/json' -d '{"start_workflows": "bound"}'
```

(`null` returns to `person`; anyone but the organisation's administrator gets `403`, and each change is audited
as `org.update`), or on *Administration → Starting workflows from a discussion*.

### The box a question is written in

The box of the home, of `/ask` and of a discussion shows **one mode** in place of an effort and a model
([ADR 0361](adr/0361-the-box-of-a-discussion-shows-one-mode-and-names-its-objects.md)). **Fast** is the first model
of the fast profile the person may use, at a low effort; **Balanced** is what the assistant itself uses; **Thorough**
is the first most capable one, at a high effort. A mode no allowed model answers is not offered. **Choose a precise
model…**, in the same menu, lists every model (one the data policy refuses is listed with why) and the five effort
levels; a pair that is none of the three modes reads **Custom** with the model's name. A change applies from the next
answer; once a discussion has begun, the menu says that it can make the whole discussion be read again. The API and
the terminal keep `model` and `effort`.

The **+** beside the mode holds what a message can be given: **Add files** (dropping and pasting work as before),
**Sources**, **Research**, which shows as a chip in the box while it is on and is taken off there, and, where the
screen offers it, **Mention an object**. A source that needs a connection puts a dot on the **+**.

### The MCP servers Ask can use

*Administration › Ask* lists the organisation's connectors under **MCP servers Ask can use** ([ADR 0277](adr/0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)). An
administrator opens a connector to Ask by ticking its row and pressing **Open to Ask** (**Close** takes it back; several rows at once, each answered on its own): every member's discussion with Ask can then read what
that server holds, **each as themselves**, so the server's own rights decide what each person sees. A plugin's
server that requires each member's own token on every call reads **with the member's own token** (ADR 0334 §10):
it can be opened like the others, and a member who has not given it sees **Give your secret**, which leads to the
secrets of their connectors in My account; until then Ask says what it could not read and sends nothing. A
connector that answers under its own identity only, an outpost, the MCP gateway and a non-MCP connector cannot be
opened; the page says why. The page also names the tools Ask is not offered (past the cap, or a name the model APIs
refuse), and a link to the connector opens the operations still closed in the organisation's policy: only the
`allowed` operations are offered. Reads are called. A write is a proposal (S63-121): Ask proposes each ticket
through the source's write operation, the member confirms each card (the card warns when the write cannot be
undone or reaches outside the organisation), and the source then writes as that member. A card that says
**Not sent** asks the member to connect their account, then confirm again. To keep a write out of Ask, leave it
under `approval` or `forbidden`.

A member sees, in the composer's **+** menu, a **Sources** entry: the number of sources Ask can use (and a dot on the
**+** when one needs a connection), which opens a list with a **Connect**, **Sign in again** or **Reconnect** button for it; the same
table, **Sources Ask can use**, is on *My connected accounts*. The entry is absent when no source is open. A source's name
opens its application in a new tab when it has an address. Both are what its server announces, unless the administrator
wrote others on the connector's page (**Name**, *Rename or link*: an alias such as "Keystone" for the connector
`ophelie`, [ADR 0292](adr/0292-a-connector-has-a-name-people-read-and-a-link.md)); the technical name never changes. A source that reads with the person's own account (`user_consent`) is
connected once, from there. One that reads with the person's sign-in (`user_exchange`) asks to **sign in
again** when the sign-in no longer reaches it (the sign-in lasts as long as the single sign-on session);
after it the person is brought back to their discussion. Until then Ask says what it could not read and goes on
without that source. To prepare a product's tickets, Ask reads the tracker and the documents as the member, then
proposes the request with the card the member confirms.

**What a discussion has left to spend** (S102-28). An installation caps what one discussion and one person's month
may spend (`policy_overrides.budget`: `per_conversation_usd`, `per_user_month_usd`, `per_installation_month_usd`,
over the manifest's; Ask ships 5 $, 50 $ and 500 $). Above the box, a discreet line says where the discussion
stands: *2.54 $ of 5 $ spent in this discussion · 12 $ of 50 $ this month* (the month part only when the
installation caps it; a discussion always has a cap, the platform's default of 5 $ when its installation names
none). From 80 % of either cap the line turns to a warning: *This discussion is close to its limit: extend it
to keep going*, and, when the person's month is near too, that the month is. The figures are the API's `budget` on the conversation
(`GET /me/conversations/{id}`: `conversation_spent_usd`, `conversation_cap_usd`, `month_spent_usd`,
`month_cap_usd`), read by the code that refuses a turn, so the line reaches its cap exactly when the next turn is
refused; the person's month counts from the first of the month (UTC), with what their turns running now reserved.
A turn its budget refuses (409 `budget_exhausted`) names the cap (`cap`: `conversation`, `person_month` or
`installation_month`, also on the stream's `error` event), and the discussion says what to do: extend it, or
wait for next month or ask an administrator to raise the cap. The list of discussions carries no
`budget` (it would read the ledger for each row).

**A cheaper model near the month's cap** (ADR 0389). Off by default. On the assistant's page, beside the budgets,
*Use the cheaper model from 80 % of the month* (`policy_overrides.cheaper_model_near_cap`) makes its discussions
answer with the organisation's cheap tier once `per_installation_month_usd` is 80 % spent. The line above the box
then says so, with the answer: *answers now come from X instead of Y*. The cheap tier is used only if a person
could choose it for that discussion (listed, enabled, allowed by the rules and by the data classes), if both
models are priced and it costs less, and, for a discussion with images, if it reads them; otherwise nothing
changes. A long discussion keeps its model too when the cheap tier's smaller window would have its history
summarised sooner: what a summary leaves out would not come back with the model. The person's chosen model is kept and comes back by itself with the next month, a raised cap or the
setting switched off. At 100 % the discussions still stop. Scheduled tasks, research runs, turns on a person's
own runner or account, and code and voice sessions are not changed.

**Extending a discussion** (S102-29). From 80 % of the discussion's own cap, a button beside the line adds one more of
the installation's `per_conversation_usd` to it: *Add 5 $ to this discussion*. The discussion goes on with its
history, as many times as the person asks. It gives nothing that opening a new discussion would not: the person's
month, the installation's and every other cap still bind, and the button goes when the person's month is spent.
`POST /me/conversations/{id}/extend` takes `seen_cap_usd`, the cap the person was shown, so a gesture sent twice
adds once; `budget.extension_usd` says what it would add. Each extension is in the audit (`conversation.extend`).

### Automations

On *Administration › Automations* (`/admin/automations`), **Automations** says whether the recipes of the organisation's members may call their
connectors (ADR 0334 §8): **No** (the default) or **Yes**, changed by an organisation administrator only. With
**No**, the house assistant makes documents from the discussion's files as before, but proposes no recipe that
calls a connector (it says that automations are off here); an automation made before is neither run nor
scheduled, its page says that automations are off, and its schedule stops at its next window. With **Yes**, a
member asks the house assistant for a repeated piece of work between sources and confirms its card; every write
it would make is proposed as one batch they confirm.

When a make ends, the discussion says so in the person's language and shows each file it made as a card that
opens it; the file's name links to its page. What a make made is kept, since the person confirmed the make: it
is listed on *Artifacts* with the rest of what they kept, and outlives its discussion until they unkeep or erase
it. A file the assistant wrote in its answer is listed there only once its owner keeps it. A make that made
nothing says that its script failed.

To change a tool, say what is wrong in the discussion that made it ("fix the calculation", "leave out the refunds").
The assistant proposes only what changes in the script, and the card says it in one sentence; **Show the change to
the script** opens the lines it changes, as the platform computed them from the tool's latest version. Nothing
changes until you confirm. If the tool's script was changed in the meantime (another revision confirmed first), the
confirmation is refused and the assistant proposes its change again on the latest version.

**Explaining a figure** ([ADR 0341](adr/0341-a-tool-is-written-explained-and-corrected-by-talking-by-someone-who-does-not-code.md)
§1). A run of an automation keeps its trace, with its outputs and for as long: what each call of a source
answered (masked; at most 64 KiB of one call's result and 4 MiB of a run's, a result over either said cut), the
lines its script printed, whether it succeeded or failed, and the figures it wrote in `out/figures.json`, each with
the inputs it was computed from. The automation's page shows a run's figures and printed lines (**Open this run**),
and `GET /artifacts/{id}/runs/{run_id}/calls` lists its calls' results a page at a time, for the owner only. Ask
the house assistant "this figure does not look right, explain it": it reads the trace (`read_run_trace`) and
quotes what the run read and computed, not what the script was meant to do. A `figures.json` that is not
`{"<name>": {"value": ..., "unit": "...", "from": [...]}}` is refused with a sentence on the run's page; the run's
documents are delivered all the same.

**Replaying a revision** (ADR 0341 §3). Before confirming a revision the house assistant proposes, **Replay on
the last run** on its card runs the proposed script on what the tool's last run read; **Replay the current
revision on this run** on an opened run does the same with the current revision and that run
(`POST /artifacts/{id}/replay`, with `action` or `run`). A replay reads nothing from a source: every call of its
script is answered from that run's trace, matched on the operation and its arguments, and a call that run did not
make is refused with a sentence naming it (the script then fails, and the replay says so). A write is answered
`proposed` and goes nowhere: a replay proposes nothing. It makes no version: what it writes is never the tool's
current version, never shared and never run by the schedule. Its run is listed as a replay, with its figures
beside the replayed run's (before, after, difference), and the discussion is told the same.

**The administration's page** (`/admin/automations`, [ADR 0356](adr/0356-a-scheduled-automation-stays-within-the-organisation-s-policy-and-is-seen-by-its-owner-and-its-administrators.md))
says the two ways an automation reaches a connector, and shows what runs.

- **Read in the member's name** lists the connectors opened to Ask (they are opened and closed on *Ask*,
  `/admin/ask`): their reads, how many the organisation's policy forbids (a schedule never makes those, a member
  still can by hand), the groups they are restricted to, and the switch **Scheduled automations may read it**.
  Turning it off asks first: schedules that read the connector stop at their next run and their owners are told.
- **Read in the connector's own identity** holds the grants described below.
- **Scheduled automations** lists every member's: owner, when it runs, the operations it reads and writes by
  connector, the agreement and its end, the next and last runs, the reads a schedule cannot make. The automation's
  name is not shown: it belongs to its owner. **Suspend** requires a reason, which the owner reads; **Resume**
  lifts it. While **Automations** is **No**, the page says that nothing runs.

### Reads granted to automations

A connector that answers under its own identity only (one organisation token) is never offered to Ask. On
*Administration › Automations*, **Read in the connector's own identity** lets an administrator grant chosen **read**
operations of such a connector to named members or groups, for their automations (recipes with tools, ADR 0334
§10): choose the connector, tick its read operations (a write is never offered, and the API refuses one; above ten
operations a search field narrows the list), limit what each may be asked, then give the members' addresses and the
groups, an expiry within a year, and why. An operation whose server gives it no description says so.

**Limit what it may be asked** has one row per argument the operation declares: no limit, exactly these values (one a
line, or ticked among those the operation declares), between a minimum and a maximum for a number, or true or false.
A call that leaves a limited argument out is refused; an argument without a limit may take any value. The fields write
the argument constraint of ADR 0128 (a JSON Schema the call's arguments must also satisfy), shown and editable under
**Advanced**: a rule the fields cannot say is kept as written. With no limit at all, the form says that the members may
read everything the operation returns, and grants anyway. The list of grants says each operation's limit as a
sentence, "no limit", or "a custom rule" with the rule to open. A granted member's automation may
then name those operations; each call is checked against the grant before it leaves and made in the connector's
own identity, by hand and on its schedule. **Revoke** stops it at the next call; an expired grant stops it too, and
the automation's run says why (`grant_constraint`, `grant_expired`, `not_granted`). Every grant and revocation is
in the audit log. While **Automations** is **No**, the grants are kept and the card says they take effect only
once it is turned on.

### An automation that reads in your name

An automation whose recipe reads a connector as you (your own sign-in, your connected account or your own secret)
reads nothing on its schedule until you agree to those reads (ADR 0338 §2). Its page says, per connector, whether a
scheduled run reads in your name or as the connector's own account, and the state of your agreement: none, active
until a date, expired, or no longer holding and why. **Agree to the reads in my name** agrees to the exact list of
the revision its schedule runs, never a write (writes are still proposed in a batch you confirm); the identity
provider may ask you to agree there first, and you come back to the page. The agreement lasts 90 days at most, and
less when your identity provider ends the session sooner: the page then says "Until …: your identity provider ends
the session then". While the automation is scheduled you are told in person before it ends; **Renew the agreement**,
there while it still holds, replaces it and leaves the schedule as it is. **Revoke the agreement** ends it at once.
A discussion whose artifact has a schedule that is on, or that you paused, is not erased by its retention. Each
scheduled run, and turning the schedule on again, count as activity in it: once the schedule is removed or stops, the discussion has its full retention after the last run.
Deleting it yourself, or an erasure, is not held back. Without an agreement, a scheduled
run does not start: the schedule stops with "agree to the reads on its page" and you are told. An agreement covers
reads, not one script: every revision of the automation that reads no more in your name, in the same way, runs
under it, so a new revision made with Ask needs no new agreement as long as it reads what you already agreed to. A
revision that reads more says so: **Move the schedule here** on it names the reads your agreement does not cover,
and **Agree to the reads of version N and move the schedule there** agrees to that revision's reads (through the
identity provider when it asks) and then moves the schedule, also on your way back from the provider; saving the
schedule's form on such a revision offers the same. That agreement replaces your previous one.

In the schedule's form, **Revision it runs** may be **The newest revision, each time**: each scheduled run then takes
the newest revision a make wrote, and the page says "It runs the newest revision, each time." A newest revision that
reads more than you agreed to is not started: the schedule stops and asks you to agree to its reads on the page.
Choosing a version number again pins the schedule to it.

**Test the scheduled run now.** A run you start with **Run it now** reads in your live session, so it proves nothing
about your schedule: a scheduled run reads under your agreement, from the offline token it sealed. Beside an
existing schedule, **Test the scheduled run now** (S102-27, `POST /artifacts/{id}/schedule/rehearse`) starts the run
the next window would start, by the same path: the revision the schedule runs, as you with your rights now, the
organisation's switch, then your agreement to its reads, which its reads in your name are made under. If it succeeds,
the window will too. It is a real run: it writes the artifact's next version and proposes its writes in a batch, as
a window does, and its runs list it as a *Test of the scheduled run*. It leaves the schedule as it was, whatever
happens: refused before it starts (no agreement that holds: `delegation_required`), it says why and starts nothing;
a read refused under your agreement while it runs is said on its run; neither stops the schedule nor moves its next
run. It works on a stopped schedule too, so you can check your agreement before setting the schedule again; not on
one an administrator suspended (`automation_suspended`).

### Finding your automations

The **Automations** tab of the Artifacts page (`/artifacts?tab=automations`) lists every artifact of yours that has a
schedule, on, turned off, stopped or suspended: when it runs, the next run, how the last scheduled run ended and what
it asks of you. A row opens the artifact's page. The home shows up to five of them, those that ask something first,
once you have one (ADR 0356 §5). The API is `GET /me/artifacts?scheduled=true`; each item's `schedule.attention` is
the first of: suspended, stopped, an agreement to give, the last run failed, the agreement ending soon, a newer version
to publish. One you turned off asks only for a publication.

### What a schedule may read

A schedule runs with nobody there, for up to the length of your agreement, so it stays within the organisation's
policy (ADR 0356). Two reads that you still get in Ask and in a run you start by hand are not made by a scheduled
run: an operation the policy marks `forbidden` (the organisation's, or the project's narrowing), and any read of a
connector an administrator keeps off schedules. While the revision names one, the automation's page lists it with
why, and neither the agreement nor the schedule is accepted (409 `not_on_schedule`, naming each operation).
Ask an administrator to allow it, then set the schedule again. A schedule that meets one later stops at its next
window and you are told; a run already started is refused at that call (`forbidden_by_policy`,
`connector_off_schedule`), and the schedule stops. A newly discovered operation is born `forbidden`, so an
administrator allows it before a schedule reads it. A read an administrator granted to your automations in the
connector's own identity (above) runs whatever these say, and writes are proposed in a batch as before.

An organisation administrator keeps a connector opened to Ask off schedules, or lets it back, with
`PUT /orgs/{org}/ask/connectors/{name}/scheduled-reads` (`{"allowed": false}`), audited as
`ask.connector.scheduled_reads`; `GET /orgs/{org}/ask/connectors` says each connector's `scheduled_reads` and how
many of its reads the organisation forbids (`forbidden_reads`). Closing and reopening it to Ask leave the value.

### Suspending an automation

The organisation's administrators (`tools:grant`) list its members' scheduled automations and suspend or resume one
(ADR 0356 §4; `GET /orgs/{org}/automations`, then `POST .../{artifact_id}/suspend` with a `reason`, or `.../resume`).
The list says who owns each, when it runs, the operations it names, the state of its owner's agreement and of its
last run: never a name, a title, a request, a script, a value or a figure.

While it is suspended, no window starts it, and its owner can neither set nor remove its schedule
(`automation_suspended`); they can still run it by hand. Their page says since when and why, and they are told in
person at the suspension and at the resume. A resume catches nothing up: the schedule goes on from its next window,
on or off as its owner had set it. Both gestures are in the audit log (`automation.suspended`,
`automation.resumed`).

### Offering a tool to groups

The owner of an automation may offer it to groups of their organisation (ADR 0338 §1). Under the automation's page,
**Offer this tool** takes the groups and a description and offers the **current revision** (its script, its tools,
its form and its present values). An automation that reads the discussion's files cannot be offered (its files are
the owner's), nor can a copy taken from someone else. The offer waits for an administrator: on *Administration ›
Automations* (`/admin/automations`), **Tools offered by members** shows each offer's script, the operations it calls and its form, with
**Approve this script** (the approval names that script's digest), **Refuse** and, once approved, **Revoke the
approval**, each with an optional reason. Every gesture is in the audit log (`tool_offer.*`).

A member of a group the offer names finds it on *Artifacts*, under **Tools offered to you**. **Take it** makes an
automation of their own, in their personal space: the offered revision, with the offer's values, no schedule, and a
discussion of its own. It runs as the member, with their connectors: a member who does not reach every operation it
names is refused, and the refusal names the connectors (`offer_out_of_reach`). The member changes its values and its
schedule and runs it, but never its script: another revision, a make in its discussion and an offer of it are
refused (`taken_tool`).

The owner sees, under each offer, who took it and on which revision, never their runs, outputs or values. When the
owner offers a newer revision and it is approved, each copy's page says so, and **Move to revision N** moves it: the
member's values are kept when they fit the newer form; otherwise the page says what to fix and the offer's values
run until the member sets theirs. Withdrawing an offer stops nobody: the copies keep running. Revoking an approval
stops the schedule of every copy, tells each member in person why, and refuses their runs (`offer_revoked`).

### Discussing a tool, and what an approval reads

A tool's page (an artifact a make wrote) has **Discuss this tool**: it opens the discussion that wrote its current
revision, where the person asks the assistant why a figure is what it is, or to change the tool; a change confirmed
there is the tool's next version (ADR 0341 §4). For a copy taken from an offer it opens the copy's own discussion,
where the script, which is its owner's, is not changed. When that discussion was erased (a kept tool outlives it) or
is no longer the person's, the page says so and offers **Start a new discussion with this tool**
(`POST /artifacts/{id}/discussion`): the tool moves to a new discussion of the assistant that made it, which opens
with its title, the file it writes, its current version, request and script. A change made there that still writes
that file is the tool's next version; the assistant calls the tool's reads in it again before it proposes the change,
as for any recipe. The move is in the audit log (`artifact.moved_to_discussion`).

On *Administration › Automations*, a pending offer's card shows, before its script, **What changed** since the last approved
revision of the same tool (ADR 0341 §5): each revision since, with the assistant's sentence of what it changes, or
else what was asked for; the changes to the approved script, line by line (cut past 64,000 characters, when the card
says so); and the figures of the revision's last replay on the same data, before and after, when there is one. A
first offer lists every revision and has no diff. Only the organisation's administrators read it.
The figures are those of the newest replay its owner ran, to its end, of exactly the offered script (the current
revision replayed from a run's page, or the same script proposed in its discussion): a replay of an older revision
or of a proposal never offered is not shown, and until the owner replays the offered revision the card says there
is none.

### Handing files to a work item

A workflow that works from documents a person received says so in its metadata
([ADR 0201](adr/0201-a-person-hands-files-to-a-work-item.md)):

```yaml
metadata:
  name: compare-documents
  version: 1
  attachments:
    accept: [pdf, xlsx]   # artifact types
    min: 2                # a start waits for this many files (default 0)
    max: 20               # distinct names at most (default 20, 50 at most)
```

A work item of a workflow that requires files (`min` of 1 or more) is filed in two steps: created
with `start: false`, given its files, then started. Creating it with `start: true` answers `422`.

```shell
# 1. file it without starting it
curl -s "$TRANIBOR_API_URL/api/v1/projects/acme:billing-api/work-items" \
  -H "Authorization: Bearer $TRANIBOR_TOKEN" -H 'Content-Type: application/json' \
  -d '{"title": "Compare the quotes", "workflow": "compare-documents", "start": false}'

# 2. hand it the files (the repeated multipart part `files`), for whoever holds `item:control`
curl -s "$TRANIBOR_API_URL/api/v1/work-items/BIL-12/files" \
  -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -F files=@quote-a.pdf -F files=@quote-b.pdf

# 3. start it; `409` while fewer than `min` files were handed
curl -s "$TRANIBOR_API_URL/api/v1/work-items/BIL-12/actions" \
  -H "Authorization: Bearer $TRANIBOR_TOKEN" -H 'Content-Type: application/json' \
  -d '{"action": "mark_agent_ready"}'
```

Each file becomes an input artifact of the work item (`201`, the artifacts, each with
`handed_by: "person"`; the artifact list shows them with `handed_by: "a2a"` when an application sent
them through the A2A door, and files sent that way count toward `min`). What is checked, before
anything is stored:

- the file's type (from its extension) is in `accept`, and its bytes are what the type says (`422`);
- its size is within the project's limit for handed files, `a2a.max_file_bytes`: 10 MiB by default,
  50 MiB at most (`413`);
- the number of distinct names after the request is within `max` (`422`);
- the work item is not finished (`409`).

The artifact's name is a slug of the file name: ASCII letters, digits, `_`, `.` and `-`, the extension
kept, 128 characters at most (`Quote A.pdf` becomes `Quote-A.pdf`). Two files of one request that reach
the same name are refused together. Handing the same name again makes revision 2; the same bytes again
make none. A name taken by a step's output is refused. Files are stored before any row is written, so a
store that fails leaves nothing behind (`502`). Each file leaves one audit entry,
`work_item.file.attached`, with the name, the digest and the size, never the content.

### Tracker items that start without `agent-ready`

A project can start tracker items on its own rules (S56-03): a ServiceNow incident in the desk's
queue, a Jira bug of a given type.

```yaml
start_rules:
  - item_type: Incident
    states: [New, "1"]
  - labels_all: [payroll, urgent]
```

When a tracker event (created, updated, labelled, moved) names an item the project does not hold
yet, the first rule whose every condition holds opens and starts it, as `agent-ready` does; the type
and state compare without case. The backup poll that catches lost webhooks asks for them too: Jira
by JQL, GitHub and GitLab by the labels a rule names (a rule on a type or a state is caught by the
webhook only). Rules are read as sentences and edited in a form, in the project's *Automatic start from the tracker* card.

A template can ship them (`defaults.start_rules`, core 0.29.2): a project born of it takes the
template's rules unless its creation request sets its own `start_rules`. The ServiceNow ITSM template
does, so a project polling a queue whose incidents carry no label opens its new incidents at once
(graalsystems/tranibor-agents#38):

```yaml
# templates/itsm-incident-triage/manifest.yaml
defaults:
  start_rules:
    - item_type: incident
      states: [New]
```

### A ticket that comes back

A work item that ended — delivered, declined, abandoned — starts again when its ticket comes back
(C1, [ADR 0125](adr/0125-a-ticket-that-comes-back-is-a-new-pass-of-its-work-item.md)): its issue is
reopened (GitHub, GitLab), a Jira status change sends it back to work — into a To Do or In Progress
status no terminal state maps to, out of the status the work item ended in or one the workflow does not
work in, so a healthcheck that closes the ticket in its own Done status does not count —, its start
label is applied again, or a trigger delivery names its key. The tracker catch-up sees it too when the
webhook was lost: GitHub's last `reopened` event, or Jira's status-category change, dated after the end.

It is a **new pass of the same work item**, never a second work item under the same key: the work item
goes back to its workflow's start state, its pass number (`recurrence`) goes up, and its interpreter starts
again under the same id. The runs, events and decisions of the earlier passes stay on its page, and those
decisions are marked `reopened`; the new pass's runs are numbered after them, and its attempts, its ticket
budget and the outputs its `when` branches read count from the pass's start. One comeback starts one pass:
a replayed delivery, a second door or a second catch-up pass finds it running. The event that started it
is recorded `reopened`. Not seen by the catch-up: GitLab and plugin trackers. GitLab's webhook sees its
`reopen`; a plugin tracker (ServiceNow) brings a work item back when its event says `reopened`, or by its
start label, not by a state change, since it names no status category.

**Received events.** The project's *Received events* card lists every webhook event, trigger call
and schedule firing that reached it, and what the platform did: `created_work_item`, `already_open`, `appended`,
`reopened`, `ignored`, `refused` (with the platform's reason, never the payload), and the tracker outcomes.

### One child work item per element, then a join

A system transition can open one child work item per element of a list and pass once every child
is settled (S38-12, ADR 0057):

```yaml
- id: t-review-each
  from: screened
  to: decided
  by: platform                       # a `system` actor; the transition does nothing else
  spawn:
    workflow: review                 # the children's workflow, in the same project
    for_each: outputs.metrics.relevant   # or fields.<name>
    title: "Review {{ item.symbol }}"
    fields: { symbol: "{{ item.symbol }}", dsr: "{{ item.dsr }}" }   # one expression keeps its type
    max_children: 20                 # a longer list is refused
    succeeded: [adopted]             # the children's states that count as a success
    min_succeeded: 1                 # fewer fails the join
  on_fail: { to: screened, max_attempts: 1, escalate_to: nothing_adopted }   # required
```

The children are keyed by the parent's key and their rank (`RESEARCH-12.1`): a retry or a replay
finds them and opens none twice. Each child signals its parent as it closes, and the parent
re-reads its children every 30 minutes in case a signal is lost; its status says how many are still
open. The join writes `documents.children` on the parent: the count per state, and each child's key,
title, final state and fields. A list that cannot be read, too long, or a child its workflow refuses,
follows `on_fail`. Children are held in the platform whatever the project's tracker
([ADR 0199](adr/0199-a-fan-outs-children-are-the-platforms.md)): on a project whose tracker keeps its
items elsewhere (Jira, GitHub, GitLab, a plugin's server), nothing is filed there for a child, and its
state, status and comments are not written there; the parent's item is. The local mode stops at a
fan-out.

### When a service does not answer

A step's activity (preparing or starting a run, asking a person, reading the gates, writing the state) is
tried five times over some thirty seconds. When what failed is an outage (the database, the model gateway,
the cluster's API or the source control cannot be reached, or answers 429 or 5xx, or nothing within the
activity's own bound), the work item does not fail: it **waits**. Its answer carries `platform_wait`
(`service`, `since`, `until`), its page says "Waiting for a platform service", and the same activity is asked
again after 30 seconds, then with a doubled delay up to five minutes, for six hours. A pause holds the next
try; a stop ends the wait and closes the work item. A refusal (4xx), a configuration error or a bug is no
outage and fails as before.

A work item that stops on an error, after that window or at once, says "Stopped by an error" with a
**Start again** button (`mark_agent_ready`), and the person who holds it (else who started it) receives a
personal notice `work_stopped`, "Your work stopped on an error".

## 6. Read what came out

In the UI, a run shows its cost, its duration, its **evidence**, its scope, its full ACP
journal, the diff and the artefacts. Under its duration, and under each run of the work item's timeline, a line
tells its phases apart: how long it waited for a runner slot, how long its sandbox took to start, how long it
worked, and how long its outcome took to reach the work item ([concepts](concepts.md), "A run's phases";
ADR 0326). Evidence is what gates read: tests actually executed,
lint, typing, coverage — or, for work that has none of those, the facts the business named.

Next to the journal, the **pod logs** tab (`GET /runs/{id}/logs`) shows what happened to the
runner's pod: the last 200 lines of its log, secrets masked, and how it ended — exit code and
the runtime's reason (`OOMKilled`, `ErrImagePull`…). It is what explains a run that failed
before the agent said anything. While the pod runs the tail is a snapshot the orchestrator
refreshes at each poll (every `heartbeat_seconds`, 60 s by default), not a stream; once the run
ends it is archived with the run (ADR 0054).

When an agent is blocked it does not guess: it asks, the ticket moves to a waiting state, a
human is notified with an SLA, and the answer resumes the workflow where it stopped. The agent that
goes on reads the answer (with who gave it and when) and, unless its conversation was reloaded (ACP
`session/load`), a bounded recap of what it had done: its plan, its last messages and calls, the question
it asked ([ADR 0223](adr/0223-an-agent-that-cannot-reload-its-conversation-reads-a-recap-after-a-human-answer.md)).

The project's overview shows, after the DORA card, the **cross-backend review**: does a review by
another coding-agent backend than the implementer's catch more than a review by the same one? Each arm
counts its reviews over the last 30 days, those that caught something (a finding filed, or an outcome
other than `done`), its catch rate and the backends that reviewed; the verdict waits for five reviews
on each side. A **required by the policy** badge marks a project whose policy sets
`review.cross_backend`. The same report is `GET /projects/{id}/metrics/cross-backend`;
`?since=YYYY-MM-DD` moves the start of the window.

The overview's **Health** card, above the spend by model and agent, says week by week whether the project's
load is going down ([ADR 0347](adr/0347-a-project-s-health-is-measured-week-by-week-by-the-platform.md)). For
each of the last eight ISO weeks (UTC, Monday to Monday; the current one is marked *in progress*): the work
items born and how many came from agents' findings (a finding filed alone, or a digest of held findings), how
many were delivered and how many declined or cancelled, the spend per delivered work item, the requests people
decided and how many people decided them, the steps the platform took by a `when` out of a state a person also
leaves by, and the median lead time to delivery. Above the table, the whole window: the share born of findings,
the share not delivered, the busiest person's share of the decisions; and a badge for each measure of the last
complete week that rose by more than 25 % against the four complete weeks before it (the share not delivered,
the cost and the human decisions per delivered work item). Delivered means a terminal state of outcome
`success`; the workflow's abandon state and a stopped work item count as cancelled, whatever the state declares.
A work item you may not read is counted in nothing, and the card says how many were left out. The same report,
with runs, retries and gate failures per delivered work item and the p90 lead time, is
`GET /projects/{id}/metrics/health?weeks=8` (1 to 26); the MCP door's `project_overview` carries the last four
weeks in short (`health`).

A ticket's whole path reads in one call: `GET /work-items/{id}/journey` returns the map of the
workflow version the ticket is pinned to, every move from state to state with the edge that
carried it (`nominal`, `reject`, `changes_requested`, `retry`, `escalate`, `default`, `resume`…),
and every step an actor took on each transition — agent runs with their verdict and evidence,
requests to people and what they decided, governed actions, and the departures of the release train
that carried the ticket before the train was removed.

The work item's page draws that journey and animates it. The workflow's path snakes across the
page; each step is a shape for who carries it — a circle for an agent, a circle with a person for a
human decision, a square for the platform, a pill for a past release train — and says in words what it
is doing: in progress (turquoise, pulsing), waiting for a person (pulsing slowly), sent back (amber),
done (green), failed (red). A review that asks for changes, a test run that fails, a rejection draw
an amber arc and count their rounds ("approved in round 2"); a detour — addressing a review, fixing
the CI — hangs under the step that sends there. A box says how many tests ran ("✓ 39 tests pass")
only under a step that changed code (`diff_files` above 0) or whose role is to test (`verify`, `test`,
`verify_prod`, `qa`): the runner runs the repository's checks after every step, and under a triage
that wrote nothing that count was the branch's tests, not the step's (#3242). The step's panel still
lists every fact measured. **Live** follows the work item as it moves;
**Replay** plays its life back event by event at 0.5×, 1× or 2×, and a stage at the bottom jumps
there. Clicking a step opens its panel: one tab per attempt, what the agent did (gates, access with
refusals first, files changed), its log — live while it runs — and, for a person still awaited, the
decision itself.

### Pages and diagrams an agent wrote (`artifacts.pages`)

Where the deployment declares a host for pages, an `html` page or a `mermaid` diagram that Ask or a step wrote opens in
the console, in a closed frame ([what a page can do](security.md#a-page-a-model-wrote-and-what-it-can-do)). The
organisation's setting `artifacts.pages` (**Administration › Artifacts**, **Web pages and diagrams**) says which run:

- `not_sourced`, the default: a page made from the discussion alone runs. One made from a source (a connector, a
  knowledge base, the web, a ticket, or written by a step) opens **inert** (S102-14, ADR 0338 §5): what it shows, in the
  design system's look, is drawn, none of its scripts runs, and it can reach nothing. The console says above it that its
  scripts do not run here. A table, an inline SVG chart or CSS still shows; a chart drawn by a script does not. A diagram
  made from a source stays its source, since a script draws it.
- `all`: such pages run their scripts as well, and can then send out what they show.
- `off`: nothing runs; a page is a download and a diagram its text.

A restricted version, one written after a file was read, one whose provenance is not recorded, a ticket's output that
holds a handed file and a page over 2 MiB never open, inert or not. The setting is read again each time the page is
opened: turned to `all`, the same page runs its scripts; to `off`, its address closes. `POST
/artifacts/{id}/versions/{n}/page` and `POST /work-items/{id}/artifacts/{ref}/page` answer `inert: true` for such a page.
A report is the platform's own page and is not affected.

### Commenting on a work item

`POST /work-items/{id}/comments` with `{"markdown": "..."}` (up to 10,000 characters; `item:control` on the
project) posts a comment through the project's tracker, on an open or an **ended** work item: the way to leave
evidence on one without reopening it. An MCP client has it as `comment_work_item`; Ask proposes it and posts
only once you confirm. The comment starts with your address and is public to whoever reads the tracker. With the
internal tracker it is kept on the work item's timeline. For a tracker outside the platform a line starting
`/word` is refused, since the tracker may run it as a command, and a work item with restricted content takes none.

A caller that may try again sends `Idempotency-Key`: your same key on the same work item posts once. After an
answer in doubt (502, a lost connection), send the same request again: the ticket is read first, and a comment
that had arrived is recorded instead of posted a second time. The signing line then carries a reference,
`(ref …)`. `comment_work_item` uses the text as the key unless you give `idempotency_key`; Ask uses the
proposal, so confirming it again after a failure posts once.

### What is running, and stopping it

**Activity** (in the *Work* group of the navigation, `/activity`) lists what is running in the
organisation now: runs `queued` or `running` and open agent sessions, newest first, then what ended in
the last hour (at most 50), so that a stop is seen to have taken effect. Each entry says what it is (the
work item's key and stage, or the session), its agent and model, how long it has been running, and its
**tokens and cost so far**. A run's spend so far is the gateway's count for the run's key, read at most
every 30 seconds and never booked: the ledger line is still written when the run ends. A run whose
gateway cannot say reads `—`, never 0. A run opens onto its steps (its events). Filters keep one
workflow, one agent or one kind (runs, sessions); a project's *Activity* entry opens the same screen
narrowed to it (`/activity?project=<slug>`). The list follows what happens live. You see only the
entries of the projects you can read.

Conversation **turns** are listed too (`kind=turn`): one entry per conversation, `running` while a turn
is in flight, then `completed`, `cancelled` or `failed` for an hour once it ended, with its agent, its
model, its assistant (the installation's id) and its tokens and cost so far. A turn is seen by the
person whose conversation it is, who may stop it, and by whoever audits its assistant
(`assistant:audit`: its owners, the administrator, the privacy officers), who sees that it runs and what
it spends, never what is said. The `assistant` filter (an installation's id) keeps only that assistant's
turns.

```bash
curl "$API/orgs/acme/activity?project=billing&agent=developer"   # {"in_flight": [...], "finished": [...]}
curl -N "$API/orgs/acme/activity/stream?kind=run"                  # the same entries, as server-sent events
curl "$API/orgs/acme/activity?kind=turn&assistant=$INSTALLATION_ID"  # one assistant's turns
```

Every stop asks **why** (1 to 500 characters), and the reason is audited with who asked
([ADR 0142](adr/0142-a-stop-interrupts-what-is-in-flight.md)):

- **Stop a run** (*Stop* on its entry, or `POST /runs/{id}/cancel` with `{"reason": "..."}`;
  `item:control` on the project). The run is cancelled where it stands, within about a second
  (`run_result_poll_seconds`, ADR 0328): its executor is stopped, its logs archived, its key closed and
  its spend booked once. The stage is not retried and does not count as an attempt; the work item waits
  for a person with "run stopped by <who>: <reason>", who reruns the stage (`rerun_stage`), stops the
  work item or moves it on. A run that has just ended keeps how it ended: the stop answers `409`.
- **Stop a work item** (*Stop* on its page, or its `stop` action with a reason). The work item stops
  **and** its run in flight is cancelled with the same reason; until S64 the run went on to the end of
  its stage. The `pause` action still leaves the run in flight alone and holds the next stage. A stopped
  work item ends in the state its workflow gives a stop
  ([ADR 0308](adr/0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md) §6): its abandon
  state (`defaults.needs_human.on_abandon`) when that state is terminal, else its first terminal state of
  outcome `cancelled`; a workflow that declares neither keeps the state the work item stopped in, and the
  closed work item reads **Stopped** (`state_display`), outcome `cancelled`. Its timeline says
  "… → abandoned: stopped". A work item that never started (`start: false`, or never marked ready) has no
  interpreter to stop: its `stop` closes it at once, the same way, without starting anything (it used to
  answer `409 interpreter_not_running` and ask to start it first); a second `stop` answers `409`.
- **Stop an agent** (*Stop the agent…* on its page, or `POST /orgs/{org}/agents/{slug}/stop`; whoever
  may change the agent's status). The agent is **suspended** first, so nothing new starts; then its
  runs `queued` or `running` in every project are cancelled as above (their work items wait for a
  person) and its open sessions are closed. The answer counts what was stopped and lists what could not
  be stopped yet, which the reconciliation retries. *Reactivate* resumes the agent and restarts nothing
  on its own. Stopping an agent that is already suspended stops what is still running and is audited
  again. The turns in flight of its conversations, whoever's they are, are cancelled as for an
  assistant (below); the conversations themselves are not closed.
- **Stop an assistant** (*Stop the assistant…* on its installation page, or
  `POST /orgs/{org}/assistants/{slug}/stop` with `{"reason": "..."}`;
  `assistant:manage`: the organisation's administrator and the assistant's owner groups). The assistant
  is marked stopped (who, when, why: `stopped` on the assistant) and reads `suspended` until it is
  resumed, whatever its readiness says, so no new turn starts. Every turn its conversations are taking
  is cancelled at its next model or tool call, on whichever API replica runs it: its spend is booked
  once and its key revoked, as when its person cancels it. The conversations stay open: their people
  read them meanwhile and continue them once the assistant is resumed. The answer counts the turns
  cancelled (`turns_cancelled`). **Resume** with `POST /orgs/{org}/assistants/{slug}/resume`: the stop
  is cleared, the status is derived again (`ready` when nothing is missing), and nothing stopped
  restarts on its own (the page shows who stopped it, when and why, and its **Resume** button); resuming an assistant that is not stopped answers `409`. Both are audited
  (`assistant.stop` with the reason, `assistant.resume`). Stopping a stopped assistant keeps the first
  stop, cancels what still runs and is audited again.

```bash
curl -X POST "$API/orgs/acme/assistants/coach/stop" -d '{"reason": "quotes a stale price list"}'
# {"slug": "coach", "status": "suspended", "turns_cancelled": 2, "not_stopped": []}
curl -X POST "$API/orgs/acme/assistants/coach/resume"    # the assistant, `ready` again
```

A conversation turn on the Activity screen says its assistant and the person whose conversation it is;
it has no Stop of its own: its assistant's stop (or its agent's) is the stop. A click on the assistant,
or `/activity?assistant=<installation id>`, keeps only that assistant's turns.

### Tokens, and what fills the context

Spend is read in **tokens** as well as money
([ADR 0141](adr/0141-tokens-and-the-context-are-read-per-scope.md)). A **Tokens and cost** panel sits on
the project's overview, on a workflow's *Tokens and cost* tab and on an agent's page (the agent in every
project): its totals give the input tokens, the part of them read from the model's cache, and the output
tokens, next to the cost; one grouping at a time (by model, stage, agent, workflow or run), in money or in
tokens, with the CSV of exactly what is shown. The organisation's **Spend** page (`/costs`) has the same
*Measure* switch for each breakdown, and adds *Top runs* and *Top assistants*; tool calls stay in money,
as they spend no model token. An assistant's installation page has the same panel, narrowed to the
assistant (`assistant=<installation id>`: its conversations' turns and its tasks), by model or agent.

The panels read the cost report with a filter: `agent` (its slug), `workflow` (its name) and `work_item`
narrow it, combined with each other and with `kind` (`model`, `tool`, `distill`, or `subscription`: the
lines of runs on a person's own subscription, with their tokens and at cost 0, see
[A personal installation](personal.md#what-a-run-on-the-subscription-spends)), `since` and `until` (both inclusive; these dates, and the
days of `group_by=day`, are UTC days); `group_by=run` names each run by
its work item's key and stage (`PAY-12 · review #2` for a second attempt). `assistant` (an assistant
installation's id) narrows it to that assistant's conversation turns and tasks, and `group_by=assistant`
names each installation by its slug, `—` for what no assistant spent. The report's `total` carries
`tokens_in`, `tokens_out`, `tokens_cached` (cache reads) and `tokens_cache_write` next to the money; the CSV
export carries the write count as its eighth column, then `imported_usd` (what an imported demonstration
history put in the line, already inside `cost_usd`; ADR 0216), then the declared currency's column when
there is one.

```bash
curl "$API/orgs/acme/costs?agent=developer&group_by=model"
curl "$API/projects/$P/costs?workflow=default&group_by=run&since=2026-11-01"
curl "$API/orgs/acme/costs?group_by=assistant"
```

A run's page has a **Context** card: what filled the model's input on the run's last call, section by
section (system prompt, platform tools, MCP tools, skills, knowledge, memory, messages, and what the
backend added that the platform did not write), against the model's input window, with the free space
left. The **total is exact** (the model's own count); the **split is estimated** (characters / 4, scaled
to the total). A model whose window the catalogue does not know shows the free space as unknown. Where it
is measured depends on the backend: every section for `prompt` agents and sessions, from the request the
container sends for `hosted` agents, and from the gateway for the coding CLIs (Claude Code, Codex,
Gemini CLI, Goose, OpenCode, Copilot CLI), which attributes what the platform wrote (playbook, `task.md`,
`CLAUDE.md`, skills, MCP tools) and counts the rest as *added by the backend*. `code` and `remote` agents
are not measurable: the platform does not see their model calls. Only numbers are kept, never the
prompt: at most one measurement per call and one per 5 seconds per run (the first, the largest of each
window and the last). `GET /runs/{id}/context-breakdown` returns the last one and the series of totals,
with the run's read right.

**Sub-agents.** `GET /runs/{id}/agents` serves the run's agent and the sub-agents it delegated to (Claude Code's
`Agent`/`Task` tool), each with its parent, status, start and end and its own tool-call count, and
`tranibor activity` shows them under their run. ACP has no notion of a sub-agent: the platform derives them
from the run's journal with one rule per backend (`tranibor_core.agent_tree`), and only for a backend that
sends the parent of the calls made inside a sub-agent (Claude Code does). opencode and the others give a flat
list: no sub-agent is guessed. Tokens and cost stay per run.

## 7. Day-2 knobs

| Symptom | Knob |
| :-- | :-- |
| Bursts of agent pods | `tranibor-orchestrator.runner.maxActive` |
| An agent pod refused with no message | `runner.limits` above the namespace `LimitRange` |
| Spend drifting | `budgets.daily_project_usd`, `ticket_usd`, alert at `alert_at_ratio` |
| Third-party API spend | `budgets.tool_calls_per_run`, cost report grouped by `kind` |
| An agent wandering outside its scope | `delivery.scope.max_diff_files`, `scope.deny_paths`, gate `scope_respected` |
| Too many findings from one run | `findings.max_per_run` |

Costs export as CSV from the project overview, grouped by day, stage, model, backend, size,
kind, agent, workflow, work item, run or assistant, and narrowed to one agent, workflow, work item or
assistant.

**Your roles.** The administration overview (Session card) lists your roles by scope instead of
repeating the organisation: `platform : org_admin` on the community edition (one organisation, whose
administrator administers the instance), `organisation : org_admin` under each organisation's name on
the enterprise edition, and `project/<slug> : <role>` for each project. `tranibor whoami` gives the
same as a table with an organisation column.

**The Organisation card.** *Administration* opens on the **Organisation** card (S40-24): the display
name and the cost currency (EUR or USD), which the organisation's administrator changes and saves
(`PATCH /orgs/{org}` with `name` and `currency`; anyone else sees the fields read-only), and the slug,
shown read-only with what it is used for. The organisation list and the switcher show the new name at
once. Only a **platform administrator** also sees *Change the slug*: it opens a confirmation listing what
the change breaks, asks for the new slug to be typed (lowercase letters, digits and dashes) and, on
success, switches the console to the new slug and reloads *Administration*. A refusal (`403`, or `409`
when the slug is taken) is shown on the card.

**Tool scripts.** *Administration → Settings* also holds **Tool scripts** (S57-05b): *Deployment
default*, *Enabled* or *Disabled*, saved by the organisation's administrator (`PATCH /orgs/{org}` with
`tool_scripts`; anyone else sees it read-only), with what the choice means for the organisation's
runs. The deployment's default and its brake are the operator's and the page does not see them. A
project's *Agents → Tool scripts* card says the organisation's choice, and warns when it has tool scripts
disabled: none of the project's runs is offered them, whatever its policy says.

**Renaming an organisation.** `PATCH /orgs/{org}` changes its `name` (its administrator) or its
`slug` (the platform administrator only: the slug is in every console URL, every qualified id
`<org>:<project>`, every MCP address `/mcp/projects/<org>:<project>`, every A2A address
`/a2a/orgs/<org>`, the CLI profiles that name `--org <slug>`, and the IdP group names
`tranibor:<org>:<group>`). Projects, members, tokens and everything below follow — they hold the
organisation by its id. A platform administrator granted by an edition extension can rename an
organisation they do not belong to (the response then carries no `role`). The old slug is kept as an
**alias** of the organisation (`aliases` in the `items` of `GET /orgs` and in the `PATCH` response, ADR 0090), so what
was copied elsewhere keeps working: `/api/v1/orgs/<old>/…` and `/a2a/orgs/<old>` (the response carries
`Link: <current URL>; rel="canonical"`), MCP addresses and qualified ids `<old>:<project>`, the IdP groups
`tranibor:<old>:<group>`, `oidc.defaultOrg` and `bootstrap.org` when they still name it, and the
sessions and API tokens issued before the rename. No other organisation can take an alias (`409`); the
organisation can take its own old slug back. A platform administrator frees an alias for good with
`DELETE /orgs/<current>/aliases/<alias>`, after which the old address answers `404`. What does not
follow: the display of copied addresses (nothing rewrites them, they only resolve) and CLI profiles that
store the old slug (they keep working, and show the old one).

**Global memories follow a slug change.** They live under a **memory key**, not under the slug: the
first time an organisation's slug changes, `settings.memory_key` is set to the old slug and never
overwritten (a second rename keeps the first key); an organisation never renamed uses its slug. The
namespace `org:<key>#memory:<store>` and the memory backend's tenant `org:<key>` use that key
everywhere (API, runs, the lexical memory), so no fact is orphaned. A slug that another organisation
keeps as its memory key cannot be reused (`409`): two organisations would share one memory tenant.

```bash
curl -X PATCH $API/orgs/acme -d '{"slug": "acme-corp", "name": "Acme Corporation"}'
```

## 7 bis. Assistants

An assistant is a plugin's agent made available to a group of people (ADR 0133). The console keeps
it simple (ADR 0139): it does not compete with claude.ai.

**Users.** *Assistants* lists the assistants of your audience; *Converse* opens a conversation in
your personal space. The answer streams in, rendered as markdown; *Cancel* stops the turn. Citations
(`[document, version]`) show under the answer, a thumb up or down counts when pressed and takes an optional comment, a write the
assistant proposes appears as a card you *Confirm* or *Refuse* (nothing is written before; the card says
until when: 24 hours after the proposal), and what it
proposes to remember appears as a card to confirm or reject. When a source needs your own account, the
answer carries a *Connect* link. Past its 24 hours a card says that it expired: *Propose again* files the same
proposal with a new deadline, without calling the model, and you confirm it as any other; when what it showed
may have changed (the source had previewed the change, or the discussion read restricted content since), ask
the assistant for it again; *Remove* takes the card away. *Memory, accounts and tasks* (one page per assistant) holds:

- *Memory*: what the assistant remembers, per space and per subject; confirm, reject, pin, delete, forget a
  space, export it, or erase everything about you (the artifacts the assistant wrote for you too, kept and
  shared ones included, and the outputs of tickets you shared, whichever assistant you ask);
- *Connected accounts*: connect through the source's own consent page, or revoke;
- *Tasks*: subscribe to a task on a cron and a time zone, run it now, pause or unsubscribe;
- *Automations*: each time a run your schedule started writes a new version of the artifact, you get one notice
  on your own notice channels, readers or not; it leads to the artifact's page, where you publish it if others read
  it. Nothing publishes by itself;
- *Inbox*: what your tasks delivered. A task you subscribed to also keeps what it delivers (its
  `deliver_outputs`, else its `report`) in **one artifact of yours** (ADR 0335): each run that ends in success
  writes its next version (the same content makes none), runs started from a discussion excepted. Share it once
  (*Share* on the artifact's page): its readers keep the version you published, you get a notice when a newer one
  is ready, and *Publish version N* on the artifact's page gives it to them, at the same address. Unsubscribing
  leaves the artifact as it is, and no run writes to it any more;
- *Sources*: which needs the assistant has, which are optional, and under whose identity they run; for each,
  what it reads, the connector it is bound to (a link to the connector's page), whether your conversations
  can reach it, and its operations, each marked when the organisation keeps it closed or when those who
  manage the assistant switched it off for this assistant. A need not bound yet says so.

The list of assistants is a table (search, pages, sort; ADR 0265): a row opens that page, an owner or an
administrator also gets a *Manage* link to the installation's page, and an administrator a *Create an
assistant* button. On the assistant's page, those who manage it get *Manage this assistant* in the header and,
on the *Sources* tab, *Change the sources and operations*, which opens the installation's page at its
*Sources and operations* card; the others read who changes them.

**Owners and administrators.** *Manage installations* (`/assistants/manage`) lists what you own, as a table
whose rows open the installation. An administrator creates an assistant on its own page (*Create an
assistant*, `/assistants/manage/new`), from an installed plugin: the configuration form is drawn from the
assistant's `config_schema`, then the audience groups, owner groups and channel; an assistant no installed
plugin ships needs its plugin installed first (the page links to the plugin library), and the console then
opens the new installation's page to bind its sources. An installation's page sets the budgets, binds each
need to a connector and switches an optional one off (card *Sources and operations*; the readiness list says
what still blocks it and who may fix it). Under each bound need, the card lists the operations the need uses
on that connector with the organisation's rule for each (allowed, on approval, forbidden), and an operation the
connector does not serve; an administrator changes the rule there, with the connector's own control
(`updateConnectorOperation`, loosening confirmed), and the card says the rule is the connector's, so it applies
to every agent and assistant that uses it. An owner who is not an administrator reads the rules. Beside the
rule, a box per operation, *Used by this assistant*, narrows what **this** assistant calls on the connector
(ADR 0281; `PUT /orgs/{org}/assistants/{slug}/bindings/{need}/operations`, the administrator's and the owner
groups', audited `assistant.operations`): an unticked operation is never offered to its conversations, its
tasks or its proposals, and a proposal made before is refused at confirmation; every other agent and assistant
using the connector keeps what the rule allows. It is a restriction only: an operation the connector forbids
or does not serve has its box disabled, and ticking never opens it. An operation a new version of the
assistant adds is on until someone unticks it, and an operation switched off here is no longer counted as
missing by the readiness. It binds each
knowledge need to knowledge bases of the organisation the owner may read (card *Knowledge
from the organisation*; nothing is copied, and a person is answered from a base only when they may read it,
ADR 0159), decides the knowledge updates the plugin proposes (accept, merge with edits, refuse, with the
diff), reads the reads journal, exports or erases what the assistant holds about a subject, and lists the
feedback candidates a thumb down proposed to the agent's owners. Its *Made of* card
(`GET /orgs/{org}/assistants/{slug}/made-of`) says what the assistant is made of and where each part is
changed: the agent (a link, its version, the model requested and the one resolved in your personal space, the
budget of one answer) and the plugin, which change only with a new plugin version; the bound connectors, the
budgets and the conversation limits, changed on this page; the guardrails, changed in the organisation's
policy. The model and the guardrails are read where your own conversations run, so they show once you have a
personal space.

## 7 ter. Administer from an MCP client

An organisation's administrator can run the work of the **Library** and **Administration** pages from their AI
client: mint a token with `tranibor tokens create --name claude-admin --scope mcp:admin --expires-in-days 30`
(or tick the administration scope in My account) and connect the client to `/mcp`. The client then lists
`admin_*` tools: it reads the installed plugins and the versions on offer, the connectors (without secrets),
the members, the policy ceiling and the organisation's recent audit entries, and it can install, upgrade or
uninstall a plugin, create or delete a plugin server's instance, set a connector's non-secret configuration,
set the policy ceiling and change an existing member's role. Each write goes through the same service as the
console and is audited with the client's name.

What stays yours, in the console: a plugin that brings a server still needs a **second administrator** (the
client answers `pending_approval` with the link, and nothing is installed until they approve), and a secret's
value, removing the ceiling, granting `org_admin` and inviting someone new are never done through a client. A
member who is not an administrator, an agent, a machine account or a token bound to a project does not see
these tools at all. See [Integrations](integrations.md#administering-from-a-client-mcpadmin) for the list.

## Known limits, stated rather than discovered

- The engine is still shaped by software in two places (ADR 0012): `StageOutputs` names
  development fields — business outputs travel by name in `outputs`, are stored on the ticket as
  artifacts and handed to the next stage as `inputs`, typed by `output_types` when they are files
  (ADR 0049) —, and most gates read a diff. `outputs_present` and `evidence_facts` are the
  business-side gates.
- The tool catalogue is listed to agents and callable, but nothing *requires* a call: a
  playbook can announce a tool the agent ignores. A `tool_called` gate reading the ledger is
  the mechanism to write (P1-6).
- Human-in-the-loop is a state with a deadline and an escalation, and a decision bar in the
  front; there is no checkpoint/resume of the agent's own context across the wait.
- The single-node bench measures **no cost** unless the embedded gateway gets a provider
  key: in *direct* mode the agent brings its own credentials and nothing is metered.
- `docs/plan/BLOCKERS.md` (French) keeps the rest, with causes and workarounds.

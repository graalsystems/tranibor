# 0386 — A search engine is a declaration, and the next one answers when one cannot

- **Status**: accepted, 2026-12-27; amended 2026-12-29 (§4, every engine the question was sent to has a
  ledger line) and 2026-12-30 (the organisation says whether a member's space accepts an engine that may
  reuse queries)
- **Concerns**: `packages/adapters` (`web_search/`, the `web_search` connector types), `packages/core`
  (`web_search.py`, `policy_ceiling.py`), `apps/api` (`services/web_search.py`, `services/space_policy.py`,
  `services/assistant_discussion_warnings.py`), `packages/contracts` (`SpacePolicy`,
  `AssistantReadinessItem`), the setup procedures; amends
  [ADR 0083](0083-web-search-is-a-governed-tool-whose-backend-declares-what-it-keeps.md) §2, keeps
  [ADR 0086](0086-firecrawl-is-self-hosted-only.md), builds on
  [ADR 0066](0066-the-organisation-egress-allowlist.md), [ADR 0087](0087-an-organisation-has-one-outbound-proxy.md)
  and [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md)

## Context

A search backend was one Python class: adding an engine took a release of the platform. And although an
organisation could declare several `web_search` connectors, only the first by name was ever asked: when it
failed, the agent got an error with a working engine declared beside it.

The quality of a self-hosted metasearch engine depends on public pages that refuse automated queries. Measured
on 2026-12-27: of the four engines one instance was given, three answered with a refusal and the fourth
returned the results of the query's first word alone, on six questions out of seven. Changing the version or
the settings changed nothing. An engine that offers an API to programs answered the seven questions.

So an organisation needs to change engine, or add one, on the day it finds out.

Two wishes were weighed against what a search query is: text written by an agent that read the work item. **An
engine is a third party that reads every question.** That makes "easy to plug" a matter of who decides, as much
as of code.

## Decision

1. **An engine is data.** `Engine` (`web_search/engine.py`) says where to ask, how the parameters and the key's
   header are named, and where the results are in the JSON answer. One piece of code reads it. A shipped engine
   (`brave`, `tavily`, `staan`) is its declaration and nothing else.
   **None is the platform's default.** Tranibor is installed on several continents, and which engine fits, where it
   processes a query and whose results it ranks best differ. An organisation chooses its engines, their order and
   the regions it accepts (`regions`); a project uses the connectors that are enabled for it, so two projects of one
   organisation may search through different engines. A setting that ties an engine to a country (`staan`'s
   `market`) has no default: the organisation gives it.
2. **An organisation declares its own engine**, without a release: connector type `web_search/http`, whose
   configuration is the declaration. It holds data only: it cannot run code, choose the text that is sent, or
   return anything but titles, links, extracts and dates. The address is `https` and carries no query string;
   an engine of the organisation's own network says `internal: true`. Firecrawl's cloud stays refused.
3. **It is named to be opened.** Its backend name is `http/<engine>`, in the ceiling, the ledger and the event.
   A ceiling that lists no `backends` opens the shipped engines, never a declared one. Its data handling is
   unknown until the organisation states it.
4. **The next engine answers when one cannot.** The eligible connectors are asked by `priority`, then by name.
   A failure, a quota, a refused host or a missing key moves to the next. Every one of them already meets the
   ceiling and the project's policy: falling back never reaches an engine the organisation did not accept.
   - One question reaches **two engines at most**.
   - An engine that failed is asked last for a minute (or for the wait it gave), in each process.
   - One search is one ledger line and one call of the run's cap, booked to the engine that answered. The event
     names the others and why (`search_tried`). *Amended on 2026-12-29, below: one search stays one call of
     the run's cap, and each engine the question was sent to has a ledger line.*
5. **What an engine cannot do is said.** One that has no date filter answers with a note that `recency` was not
   applied, instead of letting an agent take an old page for this week's.
6. **An answer the declaration does not describe is an error**, never an empty list: a wrong `results_path`
   must not read as "nothing was found".
7. **A plugin may bring a declaration, not an engine at work** (decided here, not built here). It would carry the
   fields of §2, never a key. Installing it opens nothing: an administrator sees the host, gives the key, states
   the data handling, and the ceiling must name it. A plugin that turned its own engine on would be a way out for
   every question of the organisation.

## Alternatives rejected

- **Ask several engines at once and merge.** Each query would be paid several times and read by several third
  parties, to repair a ranking that one good engine already gives. A fallback covers the outage, which is the
  need that was measured.
- **An engine as code in a plugin.** The code would have to run in the API, beside the keys, or in a server of its
  own. The second exists (a plugin's MCP server) and stays the answer for an engine that needs code; the first is
  not worth the few engines whose answer is not JSON.
- **The engine's key in the metasearch instance** (its own JSON engine). It works without a line of the platform,
  but the ceiling and the ledger would name the instance, not the third party that reads the question.
- **Any declared engine open under a ceiling without a list.** The list was read as "any shipped one"; keeping
  that meaning keeps a ceiling written yesterday from opening what is declared tomorrow.

## Consequences

- An organisation with two connectors sees its searches go to the second when the first fails. One that wants
  a single engine lists it alone in `backends`.
- `staan` declares its fields unknown: what it publishes does not settle retention, reuse and region for its API.
- An organisation's web search connector still has no test button: a bad declaration shows at the first search.

## Amendment, 2026-12-29 (finding #3952): every engine the question was sent to has a ledger line

§4 booked one line for a search, to the engine that answered. An engine that received the question and failed
was named in the event and nowhere else. A connector's `requests_per_minute` is counted on the ledger, so that
question did not count in its rate, and the spending did not show that it had left, although its provider may
bill it. When every engine failed, the second one asked was not counted at all, and when the refusal returned
was an engine's own 429, none was: it read as a refusal made before asking.

1. **One line for each engine the question was sent to**, whether it answered or not. The engine that answered,
   or the first one asked when none did, has the call's own line, as before: it names the run or the discussion.
   Each other engine asked has a line of its own, which says where the question was spent (the project, the
   work item, the agent or the assistant) and names **no run, no discussion and no person**.
2. **The rate counts them all.** `requests_per_minute` is the questions sent to that connector in the last
   minute, answered or not. An engine's own 429 answers a question that was sent: it is counted.
3. **A failed question costs nothing in the ledger.** `price_usd_per_query` is booked for the engine that
   answered. No declaration says that an engine bills a question it failed; the line is there for the day one
   has to be checked against an invoice.
4. **One search is still one call of the run's cap**, one call in the run's access record, one in the
   discussion's count and one in what a person did that day: those read the lines that name the run, the
   discussion or the person.
5. **An engine refused before it was asked has no line**: the network bound, its rate, a query that holds a
   secret, a key that cannot be read, a declaration the adapter refuses to build, an outbound proxy that cannot
   be used. Nothing was sent. Such an engine still rests for a minute and the event still names it, with
   `asked: false`; it is **not one of the two engines asked**, so the question may go on to two others, and a
   refusal is never booked to it while another engine was really asked.
   Not covered: a refusal an adapter raises from its own search before its request (no key in the
   configuration, a `site` that is no host name) reads like a failed answer, and is counted as a question that
   left. The count errs towards one question more, never one fewer.
6. **The outcome is in the event, not in the ledger.** The ledger has no column for it: a line says that a
   question left and what it cost. The call's event says why each other engine could not answer and whether the
   question reached it (`search_tried`: `provider`, `refusal`, `asked`); an entry with `asked: true` is an
   engine that has a line.

Rejected: **a line that names the run for each engine asked.** The run's cap, its access record and the parity
the live evaluations check (one line, one `tool.called` event) all read a run's tool line as one call the agent
made; a search that fell back would have counted twice. So the run's access record still names one engine, and
the event is where the other is found. **An outcome column on the ledger**: a migration, for
what the event already says; it becomes worth it the day a report must count failed questions per engine.

## Amendment, 2026-12-30 (finding #4028): the organisation says whether a member's space accepts an engine that may reuse queries

An engine is asked for a place only when its declared reuse of queries is accepted twice: by the ceiling
(`allow_query_reuse`) and by the policy of the place that searches. A project owner writes the second in the
project's policy. A member's space ([ADR 0348](0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md))
runs the default policy, which refuses reuse and which nobody edits. So an engine that declares its reuse
unknown, as `staan` does and as any engine an organisation declares without a contract does (§3), could serve
no discussion with an assistant, whatever the ceiling accepted. The only way through was to state "no reuse"
in the connector's data handling, which an administrator without such a contract should not write. And the
assistant's readiness said nothing as long as another engine served the space: the engine ranked first was
never asked, and nobody was told.

1. **The second acceptance of a member's space is the organisation's space policy's.**
   `SpacePolicy.search_query_reuse_allowed` (ADR 0348 §6), **false by default**: every existing organisation
   keeps what it had. It is the organisation administrator's alone to set, in the same request and under the
   same audit entry as the rest of the space policy (`space_policy.update`, which records the value).
2. **Never wider than the ceiling.** With a ceiling that does not accept reuse the setting changes nothing: it
   is not refused when saved, it is read under the ceiling each time a search is judged, so a ceiling tightened
   later closes it at once.
3. **Members' spaces only.** A team project's policy is taken as it is, setting on or off. The setting
   concerns reuse alone: a space's `mode` and retention cap, the engine's region and the ceiling's list of
   backends are judged as before.
4. **One place decides, for the search and for the readiness.** `web_search.judged_under(..., in_a_space)`
   reads a space's policy through `space_policy.web_search_policy`; a search (`backends_for`) and the
   assistant's readiness both go through it, so they cannot judge a space under two policies. The setting is
   read there and is not derived into each space's policy document: a change takes effect at the next search
   and writes no policy version in any space.
5. **The readiness names the engine a discussion never asks.** When the assistant names web search and a
   declared engine that reaches a personal space is out of its bounds while another one serves it, a warning
   (`web_engine_not_used`, never a blocker) names it with its reasons. When the ceiling accepts reuse and the
   space policy alone keeps the engine out, the warning says where an administrator decides it.

Rejected: **let the ceiling alone decide for a space.** It would have opened reuse in every member's space of
every organisation whose ceiling accepts it for one project's sake, without anybody deciding it for the
discussions of every member. **Derive the setting into each space's policy**, as the network and memory are:
the readiness has no space to read, so it would have rebuilt the rule beside the search, and the two could
diverge. **A setting per member**: a person would accept, for the organisation, what a third party does with
questions that may quote the organisation's work.

6. **The person is told.** Their own space's summary carries `MySpace.policy.search_may_reuse_queries`, true
   when the setting is on and the ceiling opens web search and accepts reuse too, so false while the setting
   has no effect. The overview of their space then says, in one sentence, that web searches made from it may
   go to a search engine that may reuse them, and that their organisation's administrator decided it. Nothing
   is shown otherwise. The step of a discussion still names the engine that answered.

Not covered: the sentence says that such an engine may be asked, not that one is declared, and a person is
not notified when the setting changes: they read it the next time they open their space. On a personal
installation, an owner who accepted reuse in their own space's policy is not told by this sentence. A storage
column was needed (`org_space_policies.search_query_reuse_allowed`, false for every row).

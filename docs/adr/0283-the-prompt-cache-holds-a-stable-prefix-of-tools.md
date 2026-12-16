# 0283 — The prompt cache holds a stable prefix of tools

- **Status**: accepted, 2026-12-10; story S63-128 (part 2); amends
  [ADR 0189](0189-the-platforms-own-model-calls-cache-a-stable-prefix.md) (tiers, breakpoints, "what changes
  goes last") and the wording, not the guarantee, of
  [ADR 0253](0253-an-operation-s-access-and-effects-are-the-organisation-s-to-classify-a-server-only-suggests.md) §1 and
  [ADR 0238](0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md) point 5
  (what the taint does to the tools offered)
- **Concerns**: `packages/core/.../prompt_cache.py` (`with_prompt_cache(tiers=, cache_history=)`),
  `prompt_loop.py` (`LoopTool.tier`, `LoopRequest.cache_history`), `services/conversation_toolset.py` (tiers,
  `is_shared`, `announcements`), `services/ask_sources.py` (`reach`, `shared_definition_tokens`),
  `services/conversation_web.py`, `services/conversation_decision_drafts.py`,
  `services/conversation_actions.py` (description), `services/agent_sessions.py` (`respond`),
  `metrics.py` (one series), `charts/tranibor/dashboards/costs.json`

## Context

Anthropic reads a request in the order tools, system, messages, and a cache hit is a prefix: one byte that
changes in the tools invalidates the system prompt and the history behind it. Ask's turn is offered 160 or so
tools, and the list changed between two turns of one discussion for reasons of its own:

- **The taint.** `reach` dropped the `exports_data` writes and `conversation_web.offered` dropped `web_search`
  and `web_fetch` once the discussion read restricted content. Both were also refused at the call
  (`conversation_actions.propose` returns `EXPORT_REFUSED`; `call_web` and `call_fetch` return `WITHDRAWN`), so
  the offer-time filter added nothing to the guarantee and cost the cache.
- **`draft_decision`** appeared and disappeared with the requests that wait, and its description listed them.
- **Position.** `with_prompt_cache` sorted every tool by name, so `draft_decision` sat between `ada__*` and
  `reporting__*`: a volatile tool in the middle of the stable ones.

Part 1 (ADR 0189 addendum) mended the system breakpoint and measured the cache. A cache that is shared across
the members of one organisation needs more than a stable list for one discussion: the same prefix for every
member.

## Decision

1. **Tiers.** `LoopTool.tier` (default 0, so every other caller is unchanged) orders the list: `with_prompt_cache`
   sorts by (tier, name). `turn_toolset` assigns, and `TurnToolset.announcements()` (the runner path) lists in
   the same order:

   | Tier | What | Why |
   |---|---|---|
   | 0 | the reads and the write proposals of the connectors opened to Ask that no group (`user_groups`, ADR 0279) and no per-person listing (`lists_per_person`, ADR 0285) narrows | the same for every member: the cache is shared across the organisation |
   | 1 | the platform's readers, launches, `run_task`, memory, platform proposals, the need tools, the connectors of a group or listed by person, knowledge | stable for one discussion, different between members |
   | 2 | `draft_decision`, `web_search`, `web_fetch` | can change from one turn to the next |

2. **Breakpoints, four at most.** In this order of preference: the last leading system block, the end of the first
   tier present, the last message of the history (point 4), the end of the second tier. The end of the last tier
   is the last tool, which a leading system block already covers (tools come first), so it is marked only when
   there is no system block (a one-shot call without one keeps its single tool breakpoint). A marker the caller
   already placed is counted and the budget is never exceeded.
3. **Less volatility.** The list of tools no longer changes with the taint. The `exports_data` writes and the web
   tools stay offered after a restricted read and are refused at the call, with the texts they had
   (`EXPORT_REFUSED`, `WITHDRAWN`, `WITHDRAWN_FETCH`); their descriptions say so, in words that do not depend on
   the taint. This changes what is offered, not what is allowed: a call after the taint still reaches nothing and
   books nothing. Both refusals exist at call time and are tested (`test_a_tainted_discussion_is_still_offered_the_write_and_refused_at_the_call`,
   the web tests of `test_web_in_conversation.py`). `draft_decision`'s description is static; which requests wait is
   said in the focus card of a ticket's or a project's discussion (`conversation_decision_drafts.waiting_note`),
   the last message of the prompt. An organisation's discussion has no card (S63-94: the model brought up what
   waited), so it reads what waits with `platform_get_pending_decision`, which the description names. A refused
   call costs the model one call; it is the price of a list that does not move.
4. **History breakpoint, opt-in.** `LoopRequest(cache_history=True)`, set by `agent_sessions.respond` only, marks the
   last message of the history; the focus card is added after it (`focused`, in `complete`). A one-shot call
   (title, summary, routing) does not set it: it would pay a cache write for nothing.
5. **The TTL stays 5 minutes.** A 1 hour TTL on the tier-0 breakpoint (`ttl: "1h"`, which
   `CostLedger.tokens_cache_write_1h` already books) is a later decision, to be taken on the measured hit rate.
   Verified in the source of LiteLLM v1.108.12 (the chart's version, the wheel read): `AnthropicConfig._map_tool_helper`
   forwards `tool["cache_control"]` (and the function-level one) on every tool whatever its position in the list;
   `ChatCompletionCachedContent` accepts `ttl: "5m" | "1h"`, so the field would pass through. A marker on a tool
   message's content block is forwarded to the block inside the `tool_result`. **Not verified:** that the Anthropic
   API accepts a marker there, and that a tool in the middle of the list is read as a prefix boundary: that is
   Anthropic's documented behaviour, not something this story observed.
6. **Measured.** `tranibor_ask_tool_definition_tokens{org}`, an estimate (`characters / 4`, the estimate of
   `estimate_tokens`) of the tier-0 definitions within the cap `reach` applies (`ask_sources.shared_definition_tokens`,
   from the discovered operations: an estimate, not a measure), beside the cache series of part 1.

## Consequences

- Two turns of one discussion send a byte-identical prefix up to the breakpoint although the discussion was
  tainted and a request began to wait in between; two members get the same tier-0 prefix.
- The one-shot callers (`with_prompt_cache(body)` without tiers) all sit in tier 0 as before; only the last-tool
  breakpoint disappears when a system block carries one, which says the same thing to Anthropic.
- A connector's `user_groups` or `lists_per_person` splits the shared prefix, hence tier 1. Over the cap
  (`TRANIBOR_ASK_SOURCE_TOOL_CAP`) the round-robin of `choose` could pick other tier-0 tools for members whose
  per-person connectors differ; at 161 operations under a cap of 200 it does not happen.
- Knowledge tools' descriptions (which change when a file is attached) and `propose_work_item`'s catalogue stay in
  tier 1: stable for a discussion, not volatile between turns, except at the turn a file is attached.

## Not done

- M2: the cache numbers in `AgentTurnUsage` / `ContextBreakdown` and the admin page's `prompt_cache` block are a
  `contract-change` PR of their own.
- No cache hit has been read on a real Anthropic route: the series of part 1 is how it will be seen.

## Addendum (2026-12-13, S63-138): a definition is shown shorter than it is stored

The cache makes a stable prefix cheap to read again; writing it is still paid at every cold start and at every
change of model. Measured on the three MCP servers opened to Ask in production (177 operations): 168,268
characters of descriptions and schemas, of which 35,820 (21%) are what a typed framework writes for an optional
argument and nobody reads: `title` (the property's own name again), `anyOf: [..., {"type": "null"}]` and
`default: null`.

`BrokerTool.announcement` (Ask, runs, realtime) and `shared_definition_tokens` pass the schema through
`tranibor_core.tool_schemas.concise`, which drops them. Three limits keep this a matter of wording:

- **The stored definition is untouched**, so its pin (ADR 0254) does not move and no operation closes.
- **A call is checked against the stored schema** (`check_arguments`, the `connector.call` effect). The shorter
  schema accepts nothing the stored one refuses, so a null a model sends anyway still passes.
- **A null stays where it says something**: a required argument, or one without a default, where null may mean
  "clear it" and leaving it out "do not change it".

Not shortened: descriptions. They are the server's words, and the model chooses a tool by them.

The menu of models says, once a discussion has messages, that a change makes the new model read the whole of it
again: a prompt cache belongs to one model.

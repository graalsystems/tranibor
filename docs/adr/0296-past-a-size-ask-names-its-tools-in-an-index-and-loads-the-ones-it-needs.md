# 0296 — Past a size, Ask names its tools in an index and loads the ones it needs

- **Status**: accepted, 2026-12-13; story S63-139; amends
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md) (how the operations are
  offered, not which) and [ADR 0283](0283-the-prompt-cache-holds-a-stable-prefix-of-tools.md) (a tier 3)
- **Concerns**: `services/conversation_tool_index.py`, `services/ask_sources.py` (`reach(by_index=)`, `_room`),
  `services/conversation_toolset.py` (`TurnToolset.index`, `loading`), `packages/core/.../prompt_loop.py`, the
  setting `TRANIBOR_ASK_DIRECT_TOOL_TOKENS`

## Context

Ask sends the definition of every operation of every opened connector with every model call. In production three
connectors of twenty-one are opened and that is 177 operations, the larger part of the first call of a
discussion. Two things happen as connectors are opened:

- the cost of every cold start and of every change of model grows with them, whatever the question;
- past `TRANIBOR_ASK_SOURCE_TOOL_CAP` (200) the round-robin leaves tools out. The administrator's page says
  which; the model does not know, and answers as if they did not exist. All the registered connectors
  together hold about 500 operations.

## Decision

1. **Under a limit, nothing changes.** `TRANIBOR_ASK_DIRECT_TOOL_TOKENS` (30000; 0 never) is compared with the
   estimated weight (`characters / 4`) of the definitions the turn would be sent. Below it, and within the cap,
   they are sent whole: no extra call, no choice made on less information.
2. **Above it, or above the cap, one tool names them all.** `load_tools` carries an index in its description: each
   tool's name, `(write)` when it only proposes, and the first sentence of its description (100 characters at
   most), under the name the organisation gave its connector (ADR 0292). The model names what it needs, 15 at most a call. The cap then leaves nothing out.
3. **A loaded tool is the tool.** Its definition joins the loop's list from the next call on, under its own name,
   and goes through the same code: the broker's checks, the person's identity, the proposal and its
   confirmation, the taint, the journal, the steps shown. The index lists exactly what would have been offered
   to this person. A tool that was not loaded is refused by the loop as any tool that was not offered.
4. **Loaded tools come last** (tier 3), so loading one never moves the stable prefix: only the system prompt and
   the discussion behind the tools are written to the cache again, once per loading.
5. **They stay for the discussion**, read back from its journal (`prompt.tools_loaded`).
6. **Loading is free of the turn's cap of calls** (it reaches no service) and is not shown as a step; the loop's
   `max_turns` bounds it.
7. **The platform's loop only.** A personal runner's client lists its tools once and has its own way of loading
   them: its turn keeps the whole list and the cap.

## Measured before deciding

Twenty questions a member could ask, the operations of the three production connectors (152 after a clean-up), one
model, asked which tools it would need first; the reference is what it chose with the whole definitions:

| What the model reads | Tokens, about | Has the reference's tool |
|---|---|---|
| The whole definitions | 37,000 | reference |
| Name and first sentence | 2,500 | 19 of 20 |
| Name only | 700 | 18 of 20 |

One run, one model, questions written by us, and a choice read by hand: an indication, not an evaluation. Names
alone missed a write whose name does not say what it changes.

## Alternatives rejected

- **The provider's own tool search** (`defer_loading`). It works for one family of models, its result blocks
  would have to survive two chained gateways and our history, which keeps text and tool calls only, and it was
  verified through neither. Nothing here prevents it later.
- **One generic `call_tool(name, arguments)`.** It never changes the list, but the model writes arguments against a
  schema it read in a message, and every guard, label and journal line that reads a tool's name would need to
  look inside the call.
- **A search by words.** The descriptions are in two languages and the questions in either; an index the model
  reads needs no ranking.

## Consequences

- A question that needs a connector costs one more model call, on a cached prefix.
- The first sentence of a tool's description is what gets it chosen: a server has to say there what it answers.
- The index still grows, by about 15 tokens a tool: 500 tools are some 8,000 tokens.
- Not proved: a real discussion through the index, its answers and its cost. To be read in the answer's details
  after a deployment with the limit lowered on a development installation.

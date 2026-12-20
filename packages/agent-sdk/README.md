# tranibor-agent-sdk

**This is not an agent framework: bring yours.** It is the run contract between an agent written in
Python and the Tranibor runner (ACP, MCP tools through the runner's permission check, the gateway as
the model, the result file). LangGraph, the OpenAI Agents SDK, Pydantic AI or plain Python run inside it.

## Install

Not on PyPI yet: each Tranibor release attaches the wheels to its GitHub release. Install the SDK and
`tranibor-contracts` together, at the version your platform runs:

```bash
# the wheels of the release your platform runs
pip install \
  https://github.com/graalsystems/tranibor/releases/download/v0.33.7/tranibor_contracts-0.33.7-py3-none-any.whl \
  https://github.com/graalsystems/tranibor/releases/download/v0.33.7/tranibor_agent_sdk-0.33.7-py3-none-any.whl
```

## Write an agent

Write a [Tranibor](https://github.com/graalsystems/tranibor) agent in Python. An agent is one
async function; the SDK speaks the Agent Client Protocol (ACP) to the platform's runner, so the
agent runs under the same guarantees as any coding agent: its tool calls and writes go through the
runner's permission path, its turns are counted, it is journaled, it can be cancelled, and its
result has the contract's shape.

```python
from tranibor_agent_sdk import Context, Result, agent


@agent(name="ticket-triager")
async def run(ctx: Context) -> Result:
    ticket = ctx.task  # the work item, the inputs, the expected outputs
    tools = await ctx.tools()  # the run's MCP servers
    if await tools.has("knowledge_search"):
        hits = await tools.call("knowledge_search", {"query": ticket[:200]})  # asks the guard first
    reply = await ctx.llm.chat([{"role": "user", "content": ticket}])  # the run's gateway key
    await ctx.write_output("triage.md", reply.text)  # a deliverable, after the guard allowed it
    return Result(summary="triaged", facts={"priority": "P2"})


if __name__ == "__main__":
    run.serve()
```

Package it in an image built `FROM` the Tranibor runner image, give the image a name in the
platform's `TRANIBOR_AGENT_IMAGES`, and register the agent with
`runtime: {kind: code, image: <name>, command: [python, -m, my_agent]}`. The full guide is
[docs/code-agents.md](https://github.com/graalsystems/tranibor/blob/main/docs/code-agents.md).

## What the SDK does for you

- `initialize`, `session/new` and `session/prompt` of ACP; `session/cancel` cancels your function.
- `ctx.tools().call(...)` and `ctx.write_output(...)` announce the call, send
  `session/request_permission`, and run only if the runner's guard allowed it. A refusal raises
  `PermissionDenied`.
- `ctx.llm` reads the model from the run's environment (the gateway, the run's own key).
  `ctx.llm.chat` counts as a turn; at the step's `max_turns` the agent stops with `reason=max_turns`.
- What you `return` is validated against `tranibor/StageResult/v1` and written to
  `.tranibor/result.json`; an exception becomes a `failed` result that says why. Under a runner
  before 0.30.0, which lays the step's files under the former `.choregos/`, the SDK reads and writes
  there, with the id that runner reads (ADR 0226; until 0.32.0).
- Standard output belongs to the protocol: `print` goes to standard error.

## Bring your framework

```python
# the model: every request counts as a turn against the step's max_turns
ChatOpenAI(
    model=ctx.llm.model,
    base_url=ctx.llm.base_url,
    api_key=ctx.llm.api_key,
    http_async_client=ctx.llm.http_client(),
)
# the tools: every call asks the runner's guard (not the framework's own MCP client)
from tranibor_agent_sdk.integrations import langchain  # or openai_agents, pydantic_ai

tools = await langchain.tools(await ctx.tools())
```

Frameworks are never dependencies of this package: each bridge imports its own lazily. See the
[guide](https://github.com/graalsystems/tranibor/blob/main/docs/code-agents.md#bring-your-framework).

## What it does not do

Your function is ordinary Python in the run's pod: the SDK governs what goes through it, the
sandbox (RuntimeClass, network policy, egress proxy, the run's token) bounds the rest. Calling an
MCP server or a provider directly works and skips the guard: do not.

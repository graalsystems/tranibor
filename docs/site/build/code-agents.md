---
title: Write an agent in code (Python SDK)
description: For developers. Write an agent as a Python program with the agent SDK published on GitHub, with or without a framework, test it, ship it as an image and use it in a workflow.
sidebar_position: 2.2
---

# Write an agent in code (Python SDK)

When the behaviour of an agent is a program rather than instructions (a pipeline with a few model
calls, a LangGraph graph, Python you already have), write it in Python with **`tranibor-agent-sdk`**.
The SDK is not a framework: it connects a program, written with any framework or none, to the
platform's guarantees. The runner starts your program; every tool call and every file it writes asks
the runner's permission first; every model call counts against the step's `max_turns` and the run's
budget; its result is checked like any agent's.

**What you will be able to do:** install the SDK from GitHub, write an agent, run the platform's
conformance checks on it, ship it as an image and use it in a workflow step.

**Before you start:**

- Python 3.12 (the SDK supports 3.12 only);
- the version of your instance, which your operator knows (the chart's version is the product's): the
  SDK, the runner image and the contracts move together, so take the same version for all three;
- an operator who can add an image to the platform (step 4 below);
- the right to manage your organisation's agents (an organisation administrator).

If instructions and a model are enough, a [prompt or coding agent](agents.md) is simpler: no image,
no code to maintain.

## Where the SDK lives

The SDK is open source (Apache-2.0) and lives in the Tranibor repository on GitHub:

- the source: [`packages/agent-sdk`](https://github.com/graalsystems/tranibor/tree/main/packages/agent-sdk),
  with its README and its tests;
- the examples: [`examples/agents`](https://github.com/graalsystems/tranibor/tree/main/examples/agents),
  the same agent in plain Python, on LangGraph, on the OpenAI Agents SDK and on Pydantic AI;
- the packages: each [GitHub release](https://github.com/graalsystems/tranibor/releases) carries the
  SDK's wheel (`tranibor_agent_sdk-<version>-py3-none-any.whl`) and the wheel of the contracts it
  validates against (`tranibor_contracts-<version>-py3-none-any.whl`).

It is not on PyPI yet: install it from the release, or from the repository at the release's tag.

## 1. Install it

From the release's wheels (the quickest), here for an instance in 0.34.10:

```shell
pip install \
  https://github.com/graalsystems/tranibor/releases/download/v0.34.10/tranibor_contracts-0.34.10-py3-none-any.whl \
  https://github.com/graalsystems/tranibor/releases/download/v0.34.10/tranibor_agent_sdk-0.34.10-py3-none-any.whl
```

Or from the repository at the same tag (slower: pip clones the repository for each package):

```shell
pip install \
  "tranibor-contracts @ git+https://github.com/graalsystems/tranibor@v0.34.10#subdirectory=packages/contracts" \
  "tranibor-agent-sdk @ git+https://github.com/graalsystems/tranibor@v0.34.10#subdirectory=packages/agent-sdk"
```

In a `pyproject.toml`, the same two references go in `dependencies`. Install both packages: the SDK
pins the exact version of the contracts, which pip cannot find on PyPI by itself.

## 2. Write it

An agent is one async function. `ctx` gives it the task, the run's model and the run's tools;
`run.serve()` speaks the protocol the runner expects (ACP) on standard input and output.

```python
from tranibor_agent_sdk import Context, Result, agent


@agent(name="ticket-triager")
async def run(ctx: Context) -> Result:
    ticket = ctx.task  # the work item, its inputs and the expected outputs, as text
    tools = await ctx.tools()  # the run's tools, each call checked by the runner
    context = ""
    if await tools.has("knowledge_search"):
        found = await tools.call("knowledge_search", {"query": ticket[:200]})
        context = found.text
    reply = await ctx.llm.chat(
        [
            {"role": "system", "content": "Classify the ticket: bug, feature or question. Then explain why."},
            {"role": "user", "content": f"{ticket}\n\nWhat the team already knows:\n{context}"},
        ]
    )
    await ctx.write_output("triage.md", reply.text)  # stored as an artefact of the step
    return Result(summary="triaged", facts={"has_context": bool(context)})


if __name__ == "__main__":
    run.serve()
```

| In `ctx` | What it is |
| --- | --- |
| `ctx.task`, `ctx.prompt` | the task text; the prompt the runner sent this turn (on a repair turn, the correction asked) |
| `ctx.fields`, `ctx.inputs`, `ctx.skills` | the work item's fields, the declared inputs as files, the agent's skills folder |
| `await ctx.llm.chat(messages)` | one model call through the instance's gateway, with the run's own key, counted as a turn |
| `ctx.llm.openai_client()`, `ctx.llm.http_client()` | a client to hand a framework, so that its calls are counted too |
| `await ctx.tools()` | the run's tools: `names()`, `has(name)`, `specs()`, `call(name, args)` |
| `await ctx.write_output(name, content)` | a deliverable, once the runner allowed it |
| `ctx.say(text)` | a line in the run's journal |

`Result(summary, status="done", reason=None, facts={}, outputs={}, questions=[])` is the step's
result. `facts` are named plain values a gate of the workflow can read; `questions` ask a person
before the step ends. An exception ends the step `failed` (`agent_error`), a refused permission
`permission_denied`, the turn limit `max_turns`.

**Two rules keep the guarantees.** Call tools through `tools.call`, never through the run's MCP
addresses with another client; and give a framework `ctx.llm.openai_client()` or
`ctx.llm.http_client()`, never a client built from the URL and the key. Both shortcuts work, and both
skip the runner's permission check, the journal and the turn count. Your code is ordinary Python in
the run's sandboxed pod: the sandbox (network policy, egress proxy, no secret but the run's key)
bounds what it can reach, as it bounds the shell of a coding agent.

## 3. Bring your framework

The SDK has bridges for three frameworks, under `tranibor_agent_sdk.integrations`:

| Framework | Model | Tools |
| --- | --- | --- |
| LangGraph / LangChain | `ChatOpenAI(model=ctx.llm.model, base_url=ctx.llm.base_url, api_key=ctx.llm.api_key, http_async_client=ctx.llm.http_client())` | `await langchain.tools(await ctx.tools())` |
| OpenAI Agents SDK | `OpenAIChatCompletionsModel(model=ctx.llm.model, openai_client=ctx.llm.openai_client())`, and `set_tracing_disabled(True)` (its tracing goes to OpenAI by default) | `await openai_agents.tools(await ctx.tools())` |
| Pydantic AI | `OpenAIChatModel(name, provider=OpenAIProvider(openai_client=ctx.llm.openai_client()))` | `toolsets=[await pydantic_ai.toolset(await ctx.tools())]` |

Each has a complete example in [`examples/agents`](https://github.com/graalsystems/tranibor/tree/main/examples/agents).
Another framework (Google ADK, Microsoft Agent Framework, CrewAI, smolagents…) works the same way:
give it the run's model client, and wrap `tools.call` in one of its function tools. The
[code agents reference](../../code-agents.md#bring-your-framework) has a line for each.

## 4. Check it with the conformance suite

A code agent passes the same seven checks as a coding-agent backend the platform ships: it starts,
sees its tools, answers a trivial prompt, stops when a permission is refused, leaves a valid result,
respects `max_turns`, and calls the model only with the run's key. Run them from a checkout of the
repository at your instance's tag, against your image (step 5):

```shell
git clone --branch v0.34.10 https://github.com/graalsystems/tranibor.git && cd tranibor
make conformance-agent IMAGE=registry.example.com/agents/ticket-triager:1.0.0 \
  COMMAND='["/opt/agents/triager/bin/python", "-m", "ticket_triager"]'
```

## 5. Ship it as an image

The image is built **from the runner image** of your instance's version: the runner is the
entrypoint, and your agent is the program it starts. Give the agent its own virtual environment, so
that its dependencies never shadow the runner's, under a path the image owns (`/opt/agents/...`):
under the default isolation, the agent runs as uid 1001 with a read-only root file system, and writes
only under `/workspace`, `/exchange` and `/tmp`.

A project laid out as `pyproject.toml` and `src/ticket_triager/__main__.py` (the code above):

```text
ARG TRANIBOR_VERSION=0.34.10
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM ghcr.io/graalsystems/tranibor-runner:${TRANIBOR_VERSION}
ARG TRANIBOR_VERSION
USER root
COPY --from=uv /uv /usr/local/bin/uv
COPY . /src/triager
RUN B=https://github.com/graalsystems/tranibor/releases/download/v${TRANIBOR_VERSION} \
 && uv venv /opt/agents/triager --python python3.12 \
 && uv pip install --python /opt/agents/triager/bin/python --no-cache \
      "$B/tranibor_contracts-${TRANIBOR_VERSION}-py3-none-any.whl" \
      "$B/tranibor_agent_sdk-${TRANIBOR_VERSION}-py3-none-any.whl" \
      /src/triager \
 && rm -rf /src /usr/local/bin/uv
USER 1000
```

Push the image, take its digest, and hand both to your operator. **The operator names it**: an image
is never named by a workflow or an agent, only in the platform's agent images, pinned by digest
(`global.images.agents` in the Helm values, see the
[deployment reference](../../deployment.md#images-for-jobs-and-for-agents-written-in-code)).

## 6. Register it and use it in a workflow

Register the agent with a `code` runtime. In the console: **Agents**, **New agent**, then the
**Runtime** selector, *Code (image)*: pick the image name your operator gave, write the command (one
argument per line) and the model API. Or with the API:

```json
{
  "slug": "ticket-triager",
  "display_name": "Ticket triager",
  "spec": {
    "model": "profile:standard",
    "runtime": {
      "kind": "code",
      "image": "ticket-triager",
      "command": ["/opt/agents/triager/bin/python", "-m", "ticket_triager"],
      "api_format": "openai"
    },
    "limits": { "max_turns": 10, "max_minutes": 5 }
  }
}
```

Then name it in a workflow step like any agent, under the workflow's `actors`:
`triager: { type: agent, role: triage, agent: ticket-triager }`.

The step runs in a pod of its own, from your image: the deployment's second executor
(`customImageExecutor`, `k8s_job` by default) takes every step that names its own image, since the warm
pool is made from the runner image. Publish the next version as for any agent
([Build an agent](agents.md#3-publish-the-next-version)): a version is never changed in place.

## What can go wrong

| Symptom | Why | Fix |
| --- | --- | --- |
| `pip` cannot find `tranibor-contracts` | the SDK pins the contracts, which are not on PyPI | install both packages, from the same release |
| the version is refused at publication, with a list of names | the image name is not one the operator gave | ask the operator to name the image, or use one of the names listed |
| the step fails `permission_denied` | the runner's guard refused a tool call or a write | grant the tool in the agent's version ([Tools](tools.md)), or narrow what the agent writes |
| the step fails `max_turns` | the program made more model and tool calls than `limits.max_turns` | raise the limit in a new version, or make fewer calls |
| the step fails `agent_error` | your function raised an exception | read the run's journal: the traceback is there (`print` goes to standard error) |
| the step fails at start in the agent's container | the agent cannot be read or run by uid 1001, or writes outside `/workspace`, `/exchange` and `/tmp` | install under `/opt/agents`, world-readable, as in the Dockerfile above |
| tool calls happen but do not appear in the journal | the program calls the MCP servers or the model with its own client | go through `tools.call` and the clients `ctx.llm` gives |

## Go further

- [The code agents reference](../../code-agents.md): what the SDK guarantees and what it cannot, every
  framework, the conformance suite in detail.
- [Hosted agents](../../hosted-agents.md): an agent already built for Azure AI Foundry's hosted
  contract, in Python or another language, runs unchanged.
- [Tools and network](tools.md): what an agent may call and reach.
- [Package agents as a plugin](plugins.md), to install them in other organisations.

# An agent image is built FROM the runner image (ADR 0063): the runner is the entrypoint, the agent
# is a subprocess it starts from the version's `command`. The agent gets its own virtualenv, so its
# dependencies never shadow the runner's.
#
# Build from the repository root. Outside this repository, install the SDK from the GitHub release
# instead of copying it: `uv pip install <release>/tranibor_contracts-<v>-py3-none-any.whl
# <release>/tranibor_agent_sdk-<v>-py3-none-any.whl`, with <release> =
# https://github.com/graalsystems/tranibor/releases/download/v<v> (docs/code-agents.md, "Write it").
#   docker build -f examples/agents/plain/Dockerfile \
#     --build-arg RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:<tag> -t my-registry/ticket-triager .
# Then pin the pushed image by digest in the operator's `TRANIBOR_AGENT_IMAGES`.
ARG RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:0.27.17
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM ${RUNNER_IMAGE}
USER root
COPY --from=uv /uv /usr/local/bin/uv
COPY packages/contracts /src/contracts
COPY packages/agent-sdk /src/agent-sdk
COPY examples/agents/plain /src/plain
RUN uv venv /opt/agents/plain --python python3.12 \
 && uv pip install --python /opt/agents/plain/bin/python --no-cache /src/contracts /src/agent-sdk /src/plain \
 && rm -rf /src /usr/local/bin/uv
USER 1000
# The version's runtime: {kind: code, image: ticket-triager, command: [/opt/agents/plain/bin/python, -m, choregos_agent_examples.plain]}

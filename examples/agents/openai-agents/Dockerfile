# The openai-agents example, FROM the runner image (ADR 0063). Build from the repository root:
#   docker build -f examples/agents/openai-agents/Dockerfile \
#     --build-arg RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:<tag> -t my-registry/openai-agents-triager .
ARG RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:0.27.17
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM ${RUNNER_IMAGE}
USER root
COPY --from=uv /uv /usr/local/bin/uv
COPY packages/contracts /src/contracts
COPY packages/agent-sdk /src/agent-sdk
COPY examples/agents/openai-agents /src/openai-agents
RUN uv venv /opt/agents/openai-agents --python python3.12 \
 && uv pip install --python /opt/agents/openai-agents/bin/python --no-cache /src/contracts /src/agent-sdk /src/openai-agents \
 && rm -rf /src /usr/local/bin/uv
USER 1000
# The version's runtime: {kind: code, image: openai-agents-triager, command: [/opt/agents/openai-agents/bin/python, -m, openai_agents_triager]}

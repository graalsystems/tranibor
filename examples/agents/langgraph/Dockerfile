# The LangGraph example, FROM the runner image (ADR 0063). Build from the repository root:
#   docker build -f examples/agents/langgraph/Dockerfile \
#     --build-arg RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:<tag> -t my-registry/langgraph-triager .
ARG RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:0.27.17
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

FROM ${RUNNER_IMAGE}
USER root
COPY --from=uv /uv /usr/local/bin/uv
COPY packages/contracts /src/contracts
COPY packages/agent-sdk /src/agent-sdk
COPY examples/agents/langgraph /src/langgraph
RUN uv venv /opt/agents/langgraph --python python3.12 \
 && uv pip install --python /opt/agents/langgraph/bin/python --no-cache /src/contracts /src/agent-sdk /src/langgraph \
 && rm -rf /src /usr/local/bin/uv
USER 1000
# The version's runtime: {kind: code, image: langgraph-triager, command: [/opt/agents/langgraph/bin/python, -m, langgraph_triager]}

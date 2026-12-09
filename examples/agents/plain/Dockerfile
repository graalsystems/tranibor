# An agent image is built FROM the runner image (ADR 0063): the runner is the entrypoint, the agent
# is a subprocess it starts from the version's `command`. The agent gets its own virtualenv, so its
# dependencies never shadow the runner's.
#
# Build from the repository root (until the SDK is on PyPI; then `uv pip install tranibor-agent-sdk`):
#   docker build -f examples/agents/plain/Dockerfile \
#     --build-arg RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:<tag> -t my-registry/ticket-triager .
# Then pin the pushed image by digest in the operator's `TRANIBOR_AGENT_IMAGES`.
ARG RUNNER_IMAGE=ghcr.io/graalsystems/tranibor-runner:0.27.17
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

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

# The runner image: an agent's workspace.
#
# Three principles:
#   1. **no credential** — no kubectl, no cloud, no registry; the shims refuse, the runner journals it;
#   2. **pinned versions** — the ACP agents come from `versions.lock`, Renovate proposes the
#      bumps, the conformance suite validates them;
#   3. **non-root, no capability** — the cluster's sandbox does the rest.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS builder
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY packages packages
# A workspace member (ADR 0181): uv reads every member's metadata, and this image installs none of its code.
COPY plugins/investment-research/pyproject.toml plugins/investment-research/
COPY plugins/software-delivery/pyproject.toml plugins/software-delivery/
COPY plugins/procurement/pyproject.toml plugins/procurement/
# The core's test kit (ADR 0181 round D) is a workspace member: uv reads its metadata, no image installs it.
COPY tests/testkit/pyproject.toml tests/testkit/
COPY plugins/vault-transit/pyproject.toml plugins/vault-transit/
COPY apps/api/pyproject.toml apps/api/
COPY apps/orchestrator/pyproject.toml apps/orchestrator/
RUN mkdir -p apps/api/src apps/orchestrator/src \
 && uv sync --frozen --no-dev --package tranibor-runner

# rtk (ADR 0055): the version and its digests come from `versions.lock`. `sha256sum -c` fails the
# build on a wrong digest. amd64 takes the static release binary. arm64 builds the same release from
# source, because upstream's aarch64 binary needs glibc 2.39 and bookworm has 2.36. The stage runs
# on the build platform: an LTO build of rtk takes over ten minutes natively, and the main CI builds
# arm64 under QEMU. So arm64 is cross-compiled against bookworm's glibc. The runtime stage below
# runs the result. BuildKit sets `BUILDPLATFORM`. The legacy builder (no buildx) does not, and
# falls back to an amd64 build host.
FROM --platform=${BUILDPLATFORM:-linux/amd64} rust:1.100-slim-bookworm@sha256:bb875b0f8ce726053e259034848c471840e96bfe591fd52556178ae9a05e6126 AS rtk
ARG TARGETARCH
COPY packages/runner/src/tranibor_runner/backends/versions.lock /tmp/versions.lock
WORKDIR /src
RUN set -eux; \
    version() { grep "^$1=" /tmp/versions.lock | cut -d= -f2; }; \
    release="https://github.com/rtk-ai/rtk"; \
    rtk="$(version rtk)"; \
    host="$(dpkg --print-architecture)"; \
    apt-get update && apt-get install -y --no-install-recommends curl ca-certificates; \
    case "${TARGETARCH:-${host}}" in \
      amd64) \
        curl -fsSL --retry 10 --retry-all-errors --retry-delay 20 -o rtk.tar.gz "${release}/releases/download/v${rtk}/rtk-x86_64-unknown-linux-musl.tar.gz"; \
        echo "$(version rtk-sha256-x86_64-unknown-linux-musl)  rtk.tar.gz" | sha256sum -c -; \
        tar xzf rtk.tar.gz rtk; \
        install -m 0755 rtk /usr/local/bin/rtk ;; \
      arm64) \
        curl -fsSL --retry 10 --retry-all-errors --retry-delay 20 -o rtk.tar.gz "${release}/archive/refs/tags/v${rtk}.tar.gz"; \
        echo "$(version rtk-sha256-source)  rtk.tar.gz" | sha256sum -c -; \
        tar xzf rtk.tar.gz --strip-components=1; \
        if [ "${host}" != arm64 ]; then \
          apt-get install -y --no-install-recommends gcc-aarch64-linux-gnu libc6-dev-arm64-cross; \
          rustup target add aarch64-unknown-linux-gnu; \
          export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc \
                 CC_aarch64_unknown_linux_gnu=aarch64-linux-gnu-gcc; \
        fi; \
        cargo build --release --locked --target aarch64-unknown-linux-gnu; \
        install -m 0755 target/aarch64-unknown-linux-gnu/release/rtk /usr/local/bin/rtk ;; \
      *) echo "no rtk for ${TARGETARCH}" >&2; exit 1 ;; \
    esac

# gitleaks, built from its tag: every published gitleaks up to v8.30.1 links a Go stdlib with
# CVE-2026-56857 (CRITICAL, fixed in Go 1.26.9 and 1.27.2) that the images job's Trivy gate refuses
# (S41-14c). The tag is checked against its commit; the modules are fetched by the pinned Go and
# checked against the tag's `go.sum` (`-mod=readonly`). Cross-compiled on the build platform.
FROM --platform=${BUILDPLATFORM:-linux/amd64} golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS gitleaks
ARG GITLEAKS_VERSION=v8.30.1
ARG GITLEAKS_COMMIT=83d9cd684c87d95d656c1458ef04895a7f1cbd8e
ARG TARGETARCH
WORKDIR /src
RUN git clone --quiet --depth 1 --branch "${GITLEAKS_VERSION}" https://github.com/gitleaks/gitleaks . \
 && test "$(git rev-parse HEAD)" = "${GITLEAKS_COMMIT}" \
 && CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH:-amd64}" GOTOOLCHAIN=local GOFLAGS=-mod=readonly \
    go build -trimpath \
      -ldflags "-s -w -X github.com/zricethezav/gitleaks/v8/version.Version=${GITLEAKS_VERSION}" \
      -o /out/gitleaks .

# helm, for its offline commands only (`docker/shims/helm.sh`, LEARNING-72/73): an agent that changed a
# chart could not render it before pushing, and only the project's CI told it the chart was broken. Built
# from its tag like gitleaks, so the Go that links it is the pinned one (CVE-2026-56857, S41-14c); the
# modules are checked against the tag's `go.sum` (`-mod=readonly`). Cross-compiled on the build platform.
FROM --platform=${BUILDPLATFORM:-linux/amd64} golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS helm
ARG HELM_VERSION=v4.3.3
ARG HELM_COMMIT=cd79a8946f4c14b5c153fe988f14d0b2fe32f11c
ARG TARGETARCH
WORKDIR /src
RUN git clone --quiet --depth 1 --branch "${HELM_VERSION}" https://github.com/helm/helm . \
 && test "$(git rev-parse HEAD)" = "${HELM_COMMIT}" \
 && CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH:-amd64}" GOTOOLCHAIN=local GOFLAGS=-mod=readonly \
    go build -trimpath \
      -ldflags "-s -w -X helm.sh/helm/v4/internal/version.version=${HELM_VERSION} -X helm.sh/helm/v4/internal/version.gitCommit=${HELM_COMMIT} -X helm.sh/helm/v4/internal/version.gitTreeState=clean" \
      -o /out/helm ./cmd/helm

# headroom (ADR 0055): its own venv, so its dependency tree (litellm, onnxruntime, transformers)
# never meets the runner's. `--require-hashes` checks every wheel against
# `docker/headroom/requirements.txt` (`make headroom-lock`). The Kompress model is fetched here, at
# the revision headroom pins, then loaded again with the network forbidden: a run never downloads it.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS headroom
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 HF_HOME=/opt/headroom/models
COPY docker/headroom/requirements.txt /tmp/headroom-requirements.txt
RUN uv venv /opt/headroom --python /usr/local/bin/python3.12 \
 && VIRTUAL_ENV=/opt/headroom uv pip install --require-hashes --no-deps \
      -r /tmp/headroom-requirements.txt
RUN set -eux; \
    warm='import sys; from headroom.transforms.kompress_compressor import warm_kompress_model as w; sys.exit(0 if w(allow_download=sys.argv[1] == "online") else 1)'; \
    /opt/headroom/bin/python -c "$warm" online; \
    HEADROOM_OFFLINE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 /opt/headroom/bin/python -c "$warm" offline

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
ARG NODE_VERSION=22
# npm and pnpm at exact versions, never `@latest` (S80-04): the image another day must be the same
# image. npm is raised above the one Node ships with for the CVE in its `tar` (see below).
ARG NPM_VERSION=12.2.2
ARG PNPM_VERSION=12.21.0
# `RTK_TELEMETRY_DISABLED`: rtk carries an HTTP client for its usage telemetry, and a runner
# reports to nobody but Tranibor. `HEADROOM_OFFLINE`: headroom's one switch for all its egress
# (beacon, update check, usage reporter, model downloads); its models are under `HF_HOME`. It does
# not cover the litellm it imports, which fetches its price list from GitHub at every start:
# `LITELLM_LOCAL_MODEL_COST_MAP` makes it read the copy in its own package.
# The runner's venv is NOT on `PATH` (#713): an agent's `python3` is the image's interpreter, not
# the runner's, with the runner's packages importable and no pytest. The platform's own commands are
# linked into `/usr/local/bin` below, and the runner starts by its absolute path.
ENV PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:$PATH" \
    HOME=/workspace \
    GIT_TERMINAL_PROMPT=0 \
    RTK_TELEMETRY_DISABLED=1 \
    HEADROOM_OFFLINE=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    HF_HOME=/opt/headroom/models

# A developer's working tools: git, gh, jq, ripgrep, make, the usual compilers. Debian's
# security fixes first: the base image can carry a package already fixed. git-lfs is installed but its
# filter is unregistered: Debian's package writes `filter.lfs.*` (required) into /etc/gitconfig, and the
# agent's own git would then try to download on every checkout. The runner runs `git lfs fetch` itself,
# only for the files a project's `lfs_fetch` names, and its git runs no filter (#3254).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git git-lfs gnupg jq ripgrep make build-essential tini unzip nginx \
      bzip2 libxcb1 libssl3 libzstd1 \
 && curl -fsSL https://deb.nodesource.com/setup_${NODE_VERSION}.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && npm install -g "npm@${NPM_VERSION}" "pnpm@${PNPM_VERSION}" \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /usr/share/keyrings/githubcli.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/githubcli.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh \
 && (cd / && git lfs uninstall --system) && ! git config --system --get-regexp '^filter\.lfs\.' \
 && rm -rf /var/lib/apt/lists/*

# Security scanners, used by the DoD loop and the projects' CI.
# trivy 0.76.1 is the first built with a Go without CVE-2026-56857 (1.27.3); gitleaks is built above.
COPY --from=aquasec/trivy:0.76.1@sha256:790fd66d1697395d8693d1acaa1ea702406a20f109b6fc7bac8db623eca6c06c /usr/local/bin/trivy /usr/local/bin/trivy
COPY --from=gitleaks /out/gitleaks /usr/local/bin/gitleaks
# rtk is installed but switched off: only a policy turns it on for a run (ADR 0055).
COPY --from=rtk /usr/local/bin/rtk /usr/local/bin/rtk
# headroom too: only a policy starts it, on loopback, for one run (ADR 0055). Its venv stays off
# the `PATH`, so its packages never shadow the runner's or a project's.
COPY --from=headroom /opt/headroom /opt/headroom
RUN ln -s /opt/headroom/bin/headroom /usr/local/bin/headroom

# ACP agents, at pinned versions (packages/runner/backends/versions.lock).
COPY packages/runner/src/tranibor_runner/backends/versions.lock /etc/choregos/versions.lock
RUN set -eux; \
    version() { grep "^$1=" /etc/choregos/versions.lock | cut -d= -f2; }; \
    npm install -g --allow-scripts=opencode-ai,@github/keytar,node-pty \
      "@agentclientprotocol/claude-agent-acp@$(version claude-agent-acp)" \
      "@google/gemini-cli@$(version gemini-cli)" \
      "@zed-industries/codex-acp@$(version codex-acp)" \
      "opencode-ai@$(version opencode)"; \
    # The deprecated `@zed-industries/claude-code-acp` installed `claude-code-acp` (#436): a stage
    # input that still names it (`agent.launch.command`) starts the adapter that replaced it.
    ln -s "$(command -v claude-agent-acp)" /usr/local/bin/claude-code-acp; \
    # goose (S67-12, Apache-2.0) is a release tarball, not an npm package: checked against the digest of
    # `versions.lock` before it is opened, then only its `goose` binary is installed (the tarball also
    # carries a temporal server the ACP agent does not use). Its builds need glibc 2.29 (bookworm has
    # 2.36) and `libxcb1`, installed above. codex-acp, installed with the npm agents, is a native binary
    # shipped by its package and embeds codex's core: no `codex` CLI. No secret and no config is baked
    # in: the run's launch plan writes `$HOME/.config/goose/config.yaml`.
    case "$(dpkg --print-architecture)" in amd64) arch=x86_64 ;; arm64) arch=aarch64 ;; \
      *) echo "no goose for $(dpkg --print-architecture)" >&2; exit 1 ;; esac; \
    cd /tmp; \
    curl -fsSL --retry 10 --retry-all-errors --retry-delay 20 -o goose.tar.bz2 \
      "https://github.com/block/goose/releases/download/v$(version goose)/goose-${arch}-unknown-linux-gnu.tar.bz2"; \
    echo "$(version goose-sha256-${arch})  goose.tar.bz2" | sha256sum -c -; \
    tar xjf goose.tar.bz2 -C /usr/local/bin ./goose; \
    rm goose.tar.bz2; \
    chmod 0755 /usr/local/bin/goose; \
    # `goose --version` prints the version after a blank (` 1.9.0`): compare its last word only.
    goose_home="$(mktemp -d)"; \
    test "$(HOME="$goose_home" goose --version </dev/null | awk '{print $NF}')" = "$(version goose)"; \
    rm -rf "$goose_home"

# opencode installs `@opencode-ai/plugin` from npm into each of its config directories at start, and
# the per-run egress proxy refuses `registry.npmjs.org` (S40-25b). It skips the install when the
# directory already holds `node_modules` with the package. `$HOME` is the mounted workspace volume,
# so the global directory lives under an XDG root of the image (`OPENCODE_CONFIG_HOME` in
# `backends/others.py`, set by the launch plan), owned by the runner's user because opencode also
# writes there. The provider package (`@ai-sdk/openai-compatible`) is bundled in the binary.
#
# `@opencode-ai/sdk`, which the plugin depends on, pins `cross-spawn` to exactly 7.0.6 (1.18.31, and still
# 1.19.6, the latest on 2026-12-01), which carries CVE-2026-137199 (CRITICAL; command injection when
# spawning a batch file, on Windows only), fixed in 7.1.0. An npm `overrides` replaces it with
# OPENCODE_CROSS_SPAWN, a minor release with the same API and the same dependencies, and the build
# checks that this is the only copy. Drop the override once the SDK pins a fixed version.
ARG OPENCODE_CROSS_SPAWN=7.1.2
RUN set -eux; \
    version() { grep "^$1=" /etc/choregos/versions.lock | cut -d= -f2; }; \
    mkdir -p /opt/choregos/xdg-config/opencode; \
    cd /opt/choregos/xdg-config/opencode; \
    printf '{"overrides":{"cross-spawn":"%s"}}\n' "${OPENCODE_CROSS_SPAWN}" > package.json; \
    npm install --ignore-scripts --no-audit --no-fund --save-exact \
      "@opencode-ai/plugin@$(version opencode-plugin)"; \
    test -f node_modules/@opencode-ai/plugin/package.json; \
    test "$(find node_modules -path '*/cross-spawn/package.json' | wc -l)" = 1; \
    node -e 'process.exit(require("./node_modules/cross-spawn/package.json").version === process.argv[1] ? 0 : 1)' \
      "${OPENCODE_CROSS_SPAWN}"; \
    # opencode also writes `.gitignore` and `opencode.jsonc` here at start when they are missing. In its
    # own container the agent is another uid with a read-only root (ADR 0146), and under Landlock this
    # directory is no write root in either mode: the write failed and opencode exited before
    # `initialize` (S65-04a). Started once here, it writes both; with both present it writes nothing
    # here (measured on 1.18.31 with the directory read-only and owned by another uid).
    mkdir -p /tmp/opencode-home; \
    (cd /tmp/opencode-home && HOME=/tmp/opencode-home XDG_CONFIG_HOME=/opt/choregos/xdg-config \
      OPENCODE_DISABLE_MODELS_FETCH=1 OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_LSP_DOWNLOAD=1 \
      OPENCODE_DISABLE_DEFAULT_PLUGINS=1 timeout 30 opencode acp </dev/null >/dev/null); \
    test -f .gitignore && test -f opencode.jsonc; \
    rm -rf /tmp/opencode-home; \
    chown -R 1000:1000 /opt/choregos

# OpenHands is no longer installed (docs/adr/0011-openhands-removed.md). It exposed no
# command-line ACP agent, and it was the heaviest thing in the image: its Python tree carried
# four of the fourteen CRITICALs Trivy found (`litellm`, `fastmcp`, `anyio`, `GitPython`),
# and it was what made the arm64 build interminable.

# What the image claims to contain, it contains — and what it contains starts.
#
# The `|| echo` that followed the `npm install` let a runner image without `opencode` be
# published: the pinned version did not exist on npm, the install exited with an error, the
# warning went into a build log nobody reads, and the image was signed like the others.
#
# And `command -v` is not enough. `opencode-ai` 1.x installs a launcher that downloads its real
# binary in a postinstall, and npm 12 blocks lifecycle scripts by default — a novelty inherited
# by raising npm for the CVE in its `tar`. Result: the file exists, `command -v opencode` finds
# it, and every invocation answers "opencode-ai's postinstall script was not run". Hence
# `--allow-scripts` above, and a check that **calls** each agent instead of noting its
# presence.
RUN set -eux; \
    timeout 30 claude-agent-acp --version >/dev/null </dev/null; \
    timeout 30 claude-code-acp --version >/dev/null </dev/null; \
    timeout 30 gemini --version >/dev/null; \
    timeout 30 codex-acp --help >/dev/null </dev/null; \
    timeout 30 goose --version >/dev/null </dev/null; \
    timeout 30 goose acp --help >/dev/null </dev/null; \
    timeout 30 opencode --version >/dev/null; \
    timeout 30 rtk --version >/dev/null; \
    timeout 60 headroom --version >/dev/null

# Mutation testing, for the `qa` agent of the catalogue (S33-06): a test that still passes with the
# code broken proves nothing. mutmut for Python, Stryker for JavaScript and TypeScript; pinned, and
# CALLED, like the agents above. A project with its own Python environment runs
# `uv run --with mutmut mutmut run`, documented in the agent's instructions.
ARG MUTMUT_VERSION=3.7.0
ARG STRYKER_VERSION=10.0.0
RUN set -eux; \
    pip install --no-cache-dir "mutmut==${MUTMUT_VERSION}"; \
    npm install -g "@stryker-mutator/core@${STRYKER_VERSION}"; \
    timeout 30 mutmut --version >/dev/null; \
    timeout 60 stryker --version >/dev/null

# uv, and the Pythons it manages (S59-04): a project that develops with uv (its `uv.lock`, a
# `requires-python` the image's 3.12 does not meet) is checked the way its own CI checks it —
# `uv run pytest`, `uv run ruff check .`. uv is pinned; Python 3.13 is installed HERE, at build time,
# under `/opt/uv-python`, readable by uid 1000, and `UV_PYTHON_DOWNLOADS=never` keeps a run from
# fetching an interpreter (the sandbox reaches package registries at most, never GitHub's releases).
# `python3` stays the image's 3.12 (#713): uv picks 3.13 only for a project that asks for it.
COPY --from=ghcr.io/astral-sh/uv:0.9.18@sha256:5713fa8217f92b80223bc83aac7db36ec80a84437dbc0d04bbc659cae030d8c9 /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_PYTHON_BIN_DIR=/opt/uv-python/bin
RUN set -eux; \
    export UV_CACHE_DIR=/tmp/uv-build-cache; \
    uv python install 3.13; \
    chmod -R a+rX /opt/uv-python; \
    test "$(command -v python3)" = /usr/local/bin/python3; \
    uv --version; \
    UV_PYTHON_DOWNLOADS=never uv python find 3.13; \
    rm -rf /tmp/uv-build-cache; \
    test ! -e /workspace/.local/bin/python3.13 && test ! -e /workspace/.cache/uv
ENV UV_PYTHON_DOWNLOADS=never

# Shims: defence in depth. No credential exists anyway, but an agent that tries must be
# **refused and traced**, not silently ignored: the runner reads the shim's line in the call's output
# and journals `shim.refused` (`tranibor_runner.refusal_shims.SHIMMED` lists the same tools).
# `helm` is the one tool shimmed in part (LEARNING-72/73): `docker/shims/helm.sh` runs the real binary,
# kept out of `PATH`, for the commands that render or read a chart on disk (`template`, `lint`, `show`,
# `version`), and hands every other one to the refusal under helm's own name. No kubeconfig and no
# service-account token reach the agent, so even a `template --validate` reaches no cluster.
COPY docker/shims/refuse.sh /usr/local/bin/choregos-refuse
COPY docker/shims/helm.sh /usr/local/bin/helm
COPY --from=helm /out/helm /usr/local/lib/tranibor/helm/helm
COPY docker/shims/refuse.sh /usr/local/lib/tranibor/refused/helm
RUN chmod +x /usr/local/bin/choregos-refuse /usr/local/bin/helm /usr/local/lib/tranibor/refused/helm \
 && for binary in kubectl terraform az gcloud aws docker podman; do \
      ln -sf /usr/local/bin/choregos-refuse /usr/local/bin/$binary; \
    done \
 && /usr/local/lib/tranibor/helm/helm version --short \
 && check_home="$(mktemp -d)" \
 && HOME="$check_home" helm version --short \
 && ! HOME="$check_home" helm install x /tmp 2>/dev/null \
 && rm -rf "$check_home"

# `/hosted-workspace`: the copy of the working tree a hosted container works in (S41-18). Docker
# gives a new named volume the ownership and mode of the directory it is mounted on; the setgid bit
# keeps what the container writes in group 1000, which the runner reads back.
#
# `agent` (uid 1001, the runner's group): the uid the agent's own container runs as (ADR 0146,
# `separate_agent.AGENT_UID`, the chart's `runner.sandbox.agentUid`). Without a name for it, every tool
# that looks its user up failed in the agent's shell: `initdb` stopped on "could not look up effective
# user ID 1001", so a project's database tests could not run there (LEARNING-70, #3246), and `whoami`,
# `getpass.getuser()` and ssh failed alike. No home of its own: the pod gives it `HOME`.
RUN useradd --uid 1000 --create-home --home-dir /workspace --shell /bin/bash choregos \
 && useradd --uid 1001 --gid 1000 --no-create-home --home-dir /workspace --shell /bin/bash agent \
 && mkdir -p /workspace /hosted-workspace && chown -R 1000:1000 /workspace /hosted-workspace /etc/choregos \
 && chmod 2775 /hosted-workspace

# nginx, for `validate_nginx_config` only (ADR 0052): `nginx -t` parses a configuration of the
# workspace and stops; nothing is started, nothing listens. It runs as uid 1000, so the paths a
# configuration usually names for its logs and temporary files (Debian compiles in
# `/var/log/nginx/access.log`) must be writable by it; the tool moves the pid file itself.
RUN mkdir -p /var/log/nginx /var/lib/nginx \
 && chown -R 1000:1000 /var/log/nginx /var/lib/nginx \
 && nginx -v

WORKDIR /app
COPY --from=builder --chown=1000:1000 /app /app
# The runner must START in this image. `uv sync --package tranibor-runner` installs only what
# that package declares, where the development environment has far more: a forgotten
# dependency only showed at the first agent launched in a cluster, as a `ModuleNotFoundError`
# (it happened with `pydantic-settings`). Here, the build fails.
RUN /app/.venv/bin/tranibor-runner --help >/dev/null
# A job step's command comes from the image the operator maps for it (`TRANIBOR_JOB_IMAGES`, ADR 0056),
# built FROM this one: the `investment-research` plugin's `tranibor-quant` is in its own job image
# (`plugins/investment-research/Dockerfile`, ADR 0181 O4-3), not here.
# The platform's commands, by name, for whoever calls them so (a Tekton step's `tranibor-runner run`),
# without putting the venv's `python3` in front of the workspace (#713). The former names left with
# 0.34.0 (ADR 0226 R5).
RUN set -eux; \
    for command in tranibor-runner tranibor-tools; do \
      ln -s "/app/.venv/bin/$command" "/usr/local/bin/$command"; \
    done; \
    test "$(command -v python3)" = /usr/local/bin/python3; \
    python3 -c 'import sys; assert sys.prefix == sys.base_prefix, sys.prefix'; \
    if python3 -c 'import tranibor_runner' 2>/dev/null; then exit 1; fi; \
    tranibor-runner --help >/dev/null
# headroom must hand the gateway's budget refusal to the agent as the gateway wrote it, or a spent
# key looks like a silent agent and is retried with a fresh one (S37-12): the image's headroom, a
# fake gateway refusing for budget, and the runner's own detector, with no network.
COPY docker/headroom/relays_budget_refusal.py /tmp/relays_budget_refusal.py
RUN timeout 180 /app/.venv/bin/python /tmp/relays_budget_refusal.py && rm /tmp/relays_budget_refusal.py
# `/tmp` is emptied as well: the build's checks left root-owned, 0755 directories there (`.local`,
# `.config`, `opencode`, `data-gym-cache`, ...), and a tool that writes under one of them as the runner's
# user fails (goose panicked on `$HOME/.local/state` with `HOME=/tmp`, #2653; tiktoken's cache is
# `/tmp/data-gym-cache`).
RUN find /tmp -mindepth 1 -delete && test -z "$(ls -A /tmp)"
# `/workspace` is the build's `$HOME`: every step above left its caches there (`.npm`, `.cache`, `.config`,
# `.gemini`, `.local`, and a root-owned `.headroom`). A run's tree must start EMPTY, and on Docker it
# starts as this directory (`local_docker` runs the runner on it; a new volume is filled from it). With
# them, the runner took a fresh tree for a replay's leftovers and checked nothing out (S65-04c keeps the
# files of a tree that has content), so the agent found an empty repository; and the root-owned
# `.headroom/` could not be reverted, which blocked every step on scope (S65-04a, measured with
# claude-agent-acp). The build fails if anything is left.
RUN find /workspace -mindepth 1 -delete && test -z "$(ls -A /workspace)"
WORKDIR /workspace
USER 1000
ENTRYPOINT ["/usr/bin/tini", "--", "/app/.venv/bin/tranibor-runner"]
CMD ["run"]

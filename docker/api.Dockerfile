# Tranibor API **and** Temporal workers: one file, two targets.
#
# The two images carry exactly the same dependencies and the same code — the worker is just the
# API with another command. Splitting them into two Dockerfiles had a real cost:
# `orchestrator.Dockerfile` started from `choregos-api:latest`, that is, from an image that does
# not exist at the first build and that afterwards comes from the **previous** commit — the
# workers would have shipped yesterday's code without anything saying so. Two targets
# (`--target api`, `--target worker`) of one build settle both.
# Extra certificate authorities for the downloads below, EMPTY here (`docker/build-ca.sh`): a build
# behind a TLS-inspecting proxy passes its authority with `--build-context build-ca=<directory>`
# (`docs/deployment.md`, "Building behind a TLS-inspecting proxy"). Only the stages that download
# mount it, and none of them is shipped: no published image carries the authority.
FROM scratch AS build-ca

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS builder

ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
WORKDIR /app

# The metadata first: the dependency cache survives code changes.
COPY pyproject.toml uv.lock README.md ./
COPY packages/contracts/pyproject.toml packages/contracts/
COPY packages/core/pyproject.toml packages/core/
COPY packages/adapters/pyproject.toml packages/adapters/
COPY packages/runner/pyproject.toml packages/runner/
COPY packages/tools-mcp/pyproject.toml packages/tools-mcp/
COPY packages/playbooks/pyproject.toml packages/playbooks/
COPY packages/cli/pyproject.toml packages/cli/
COPY apps/api/pyproject.toml apps/api/
COPY apps/orchestrator/pyproject.toml apps/orchestrator/
# `/bin/sh` does not expand braces: they created a directory literally named
# `packages/{contracts,core,…}`, which uv then took for a workspace member without a
# `pyproject.toml`.
RUN for p in contracts core adapters runner tools-mcp playbooks cli; do mkdir -p "packages/$p/src"; done \
 && for a in api orchestrator; do mkdir -p "apps/$a/src"; done

COPY packages packages
# Workspace members the image does not install: uv reads their metadata, the API never imports them. The
# procurement plugin's command (ADR 0202), and the test kit of the suites (ADR 0181, round D: test code,
# under `tests/`, which the image does not carry).
COPY plugins/procurement/pyproject.toml plugins/procurement/
COPY tests/testkit/pyproject.toml tests/testkit/
COPY apps/api apps/api
COPY apps/orchestrator apps/orchestrator
# The first-party plugins' extensions (ADR 0181): the published API and worker load them from the
# `tranibor.plugins` entry point, so no deployment loses a connector type when it leaves the core.
COPY plugins/investment-research plugins/investment-research
COPY plugins/software-delivery plugins/software-delivery
COPY plugins/vault-transit plugins/vault-transit
# The project templates (manifest, scaffold): provisioning reads them at run time.
# The image lacked them — `provisioning.py` looked for `/app/templates`, which did not exist,
# and no project with a template could be provisioned from a pod (stocktake of 2026-09-24,
# P1-4).
COPY templates templates
# The eval matrix's reference tickets and toy repositories (S12-01): `activities/evals.py` reads
# them from `/app/tests/fixtures`. The image did not carry them, and a live matrix on dev played
# nothing and published four empty cells (S37-13).
COPY tests/fixtures/tickets tests/fixtures/tickets
COPY tests/fixtures/repos tests/fixtures/repos
# `uv sync` accepts only one `--package`: two occurrences fail the build
# ("the argument '--package <PACKAGE>' cannot be used multiple times"). The `worker` target
# shares this builder, so it must carry both applications — the whole workspace is synced,
# which holds them and nothing heavier.
# The agent SDK (a package for agent authors: openai, the ACP SDK) is not something the API or the
# workers run: it stays out of the image. Nor is the outpost daemon (ADR 0147): it is the program an
# outpost's operator runs in their own network, with an image of its own (`outpost.Dockerfile`), and
# the platform serves its door without ever importing it.
# Nor is the SNI relay (ADR 0244 §1): a program its
# operator runs elsewhere, which nothing of the core imports.
# The procurement plugin's command (ADR 0202) runs in its own job image: not installed here either. Nor
# is the test kit, which only the suites import. Nor is the render check (ADR 0309 §6, S97-04) or its
# browser library: no page is ever opened in the API's process (`tests/architecture/test_no_page_in_the_api.py`).
RUN --mount=type=bind,from=build-ca,target=/mnt/build-ca --mount=type=bind,source=docker/build-ca.sh,target=/mnt/build-ca.sh \
    . /mnt/build-ca.sh && uv sync --frozen --no-dev --all-packages \
    --no-install-package tranibor-agent-sdk --no-install-package tranibor-outpost \
    --no-install-package tranibor-procurement --no-install-package tranibor-testkit \
    --no-install-package tranibor-sni-relay --no-install-package tranibor-render-check \
    --no-install-package playwright

# SkillSpector, the skill gate's second scanner (ADR 0095), in an environment of its own: its
# dependencies (LangGraph, YARA…) are not the platform's, and the API runs it as a child process,
# offline, through `tranibor_api/scanners/skillspector_offline.py`. Pinned to the commit of v2.13.1;
# a bump re-runs `apps/api/tests/test_skill_scanner.py` against the new release.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS skillspector
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
ARG SKILLSPECTOR_COMMIT=f3b25697d76256998ca9d42c198d256258d4c035
RUN --mount=type=bind,from=build-ca,target=/mnt/build-ca --mount=type=bind,source=docker/build-ca.sh,target=/mnt/build-ca.sh \
    . /mnt/build-ca.sh && uv venv /opt/skillspector --python /usr/local/bin/python3.12 \
 && VIRTUAL_ENV=/opt/skillspector uv pip install \
    "skillspector @ https://github.com/NVIDIA/SkillSpector/archive/${SKILLSPECTOR_COMMIT}.tar.gz" \
 && /opt/skillspector/bin/skillspector --version

# The Hubble CLI, for the `cilium` connector's flows (ADR 0052): Relay speaks gRPC only, and
# `hubble observe -o jsonpb` is the client the Cilium project maintains. Built from the release's
# source, not taken as its binary: every published hubble up to v1.20.2 links a Go stdlib with
# CVE-2026-56857 (CRITICAL, fixed in Go 1.26.9 and 1.27.2) that the image's Trivy gate refuses.
# The tag is checked against its commit, the build is offline (`-mod=vendor`, the dependencies are
# in the tag), and the Go image is pinned by digest. v1.20.6 and not v1.19.4: the latter vendors
# grpc-gateway/v2 v2.27.1, CVE-2026-37236 (CRITICAL, fixed in v2.29.0), which stopped the 0.34.1
# release at the same gate; v1.20.6 vendors v2.29.0 and asks for the Go 1.27.5 pinned here. Not
# v1.17.0 either: it carried three CRITICAL CVEs (cilium, grpc, Go stdlib) (#490). Any bump re-checks
# the `observe` flags the connector uses (v1.20.6: the twelve of `netops/hubble.py` all defined).
# Cross-compiled on the build platform: Go needs no emulation for arm64.
FROM --platform=${BUILDPLATFORM:-linux/amd64} golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e AS hubble
ARG HUBBLE_VERSION=v1.20.6
ARG HUBBLE_COMMIT=f88b0fec7fc6900fc10c2d1d0a63f51093110791
ARG TARGETARCH
WORKDIR /src
RUN --mount=type=bind,from=build-ca,target=/mnt/build-ca --mount=type=bind,source=docker/build-ca.sh,target=/mnt/build-ca.sh \
    . /mnt/build-ca.sh && git clone --quiet --depth 1 --branch "${HUBBLE_VERSION}" https://github.com/cilium/hubble . \
 && test "$(git rev-parse HEAD)" = "${HUBBLE_COMMIT}" \
 && CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH:-amd64}" GOTOOLCHAIN=local GOFLAGS=-mod=vendor \
    go build -trimpath -ldflags "-w -s \
      -X 'github.com/cilium/cilium/hubble/pkg.GitBranch=${HUBBLE_VERSION}' \
      -X 'github.com/cilium/cilium/hubble/pkg.GitHash=${HUBBLE_COMMIT}' \
      -X 'github.com/cilium/cilium/hubble/pkg.Version=${HUBBLE_VERSION#v}'" \
    -o /out/hubble .

# The native `tranibor` CLI binaries (S62-07; `tranibor-<platform>` since ADR 0226 R5), served by the
# instance (S62-08): EMPTY here. The release replaces this stage with the signed binaries, their SHA256SUMS and manifest.json
# (`--build-context cli=dist/cli`, `release.yml`); any other build (compose, CI) leaves it empty, and
# the image then has no /opt/tranibor/cli/ — the instance says no CLI is bundled in this build.
FROM scratch AS cli

# The native `tranibor-outpost` binaries, a person's runner (S89-26b, ADR 0262), served at `/downloads/outpost/`
# for `tranibor local up`: EMPTY here, like `cli`; the release fills it (`--build-context outpost=dist/outpost`).
FROM scratch AS outpost

# `cosign`, the release binary checked against the release's checksums: the release's binaries are
# built with Go 1.27.3, but the `ghcr.io/sigstore/cosign/cosign:v3.1.4` image is a separate build,
# with Go 1.27.1, which links CVE-2026-56857 (measured with `go version`, S41-14c).
FROM --platform=${BUILDPLATFORM:-linux/amd64} golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e AS cosign
ARG COSIGN_VERSION=v3.1.4
ARG COSIGN_SHA256_AMD64=424e2c97d0b45fd7a6b608a87f090f35633f4c23ece5f092d48bba11aaf4bbfa
ARG COSIGN_SHA256_ARM64=ade83b7aac62e131cacfe96d958948b2150cc9efec46a570a2649b8e27dedad2
ARG TARGETARCH
RUN --mount=type=bind,from=build-ca,target=/mnt/build-ca --mount=type=bind,source=docker/build-ca.sh,target=/mnt/build-ca.sh \
    . /mnt/build-ca.sh && set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) sum="${COSIGN_SHA256_AMD64}" ;; \
      arm64) sum="${COSIGN_SHA256_ARM64}" ;; \
      *) echo "no cosign for ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    mkdir -p /out; \
    curl -fsSL --retry 10 --retry-all-errors --retry-delay 20 -o /out/cosign \
      "https://github.com/sigstore/cosign/releases/download/${COSIGN_VERSION}/cosign-linux-${TARGETARCH:-amd64}"; \
    echo "${sum}  /out/cosign" | sha256sum -c -; \
    chmod 0755 /out/cosign

# The user documentation (`docs/site/**`, S62-10, ADR 0150), Markdown only: the MCP door's `docs_search`
# and `docs_read` serve it, so an assistant reads the documentation of this very version, behind the
# firewall. The whole of `docs` enters this throwaway stage because `docs/site` may not exist yet (a
# COPY of a missing path fails the build); only its `.md` and `.mdx` files reach the image. Nothing
# serves images through the door, so none is carried. An empty result: "no bundled documentation".
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS docs
COPY docs /src/docs
RUN mkdir -p /out \
 && if [ -d /src/docs/site ]; then cd /src/docs/site \
    && find . -type f \( -name '*.md' -o -name '*.mdx' \) -exec cp --parents {} /out/ \; ; fi
# What a console in French calls the buttons and pages the documentation names in English (S63-182), read from
# the console's catalogues: `docs_read` says it after a part of a page.
COPY tools/console_names.py /src/console_names.py
COPY apps/web/src/lib/i18n /src/i18n
RUN if [ -d /src/docs/site ]; then \
      python /src/console_names.py --docs /src/docs/site --catalogues /src/i18n --out /out/.console-names.json; fi

# Base common to both targets (stage `commun`): nothing that decides what the container does.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS commun
# `PIP_PYTHON`: the enterprise edition's image is built FROM this one and adds its wheel
# (ADR 0024). The venv, created by uv, has no `pip`; the one on the PATH is the system's. Without
# this line, `pip install --no-deps choregos_ee-*.whl` succeeds and drops the wheel in `~/.local`,
# outside the venv — the image builds, starts, and runs as `community` without a word. Tried
# on `choregos-api:0.8.3` on 2026-09-28; `tests/packaging/test_image_ee.py` guards it.
ENV PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" PIP_PYTHON=/app/.venv/bin/python
# Debian's security fixes, applied at build time: the base image (a tag, rebuilt at its own pace)
# can carry a package already fixed in `bookworm-security` — perl-base 5.36.0-7+deb12u3 and its
# three CRITICALs stopped release 0.16.0 at the Trivy scan.
# Tesseract and its languages: the local OCR model, `local/tesseract`, reads a knowledge base's PDF pages
# that hold no text layer (ADR 0354 §3), in a child process with a bare environment. One language per
# search language a base may take (`knowledge/language.py`); about 90 MB with French and English.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends ca-certificates tini \
    tesseract-ocr tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa \
    tesseract-ocr-ita tesseract-ocr-nld tesseract-ocr-por \
 && rm -rf /var/lib/apt/lists/* \
 && tesseract --list-langs | grep -qx fra \
 && useradd --uid 1000 --create-home --shell /usr/sbin/nologin choregos
# The Hubble CLI, built above. The connector runs here (API and workers), never in the runner.
COPY --from=hubble /out/hubble /usr/local/bin/hubble
RUN hubble version
WORKDIR /app
COPY --from=builder --chown=1000:1000 /app /app
# The plugins the platform ships (ADR 0093 §6, S43-09): the built-in agents left the core for
# `graalsystems/tranibor-agents`, and their signed archives, pinned by `plugins.lock`, are the
# offline directory the chart's `global.plugins.offline` names by default and the catalogue reads.
# Read only: a plugin is never changed in place.
COPY plugins/offline /opt/choregos/plugins
# The same directory under the new name, which the personal bundle names (`deploy/personal/compose.yaml`).
COPY plugins/offline /opt/tranibor/plugins
# The three sample offers the local install's seed hands to its procurement work item (S85-11): the
# plugin's own text-layer test fixtures, copied from where they live (`PROCUREMENT_SAMPLES` of
# `tranibor_api.local_demo`; `tests/dev/test_local_install.py` keeps the two lists equal).
COPY plugins/procurement/tests/fixtures/alderbrook-offer.pdf plugins/procurement/tests/fixtures/brightfield-offer.docx plugins/procurement/tests/fixtures/corvane-prices.xlsx /opt/choregos/samples/procurement/
# The source revision, read by `GET /edition` for the console's About panel (S42-12). Last, so a
# new commit invalidates no layer above. Empty when the image is built by hand; the API then says so.
ARG REVISION=""
ENV TRANIBOR_BUILD_REVISION=$REVISION
USER 1000
ENTRYPOINT ["/usr/bin/tini", "--"]

# --- Target `api`: the HTTP service.
FROM commun AS api
# `cosign`: publication verifies a hosted agent's image signature on its digest (S41-14, ADR 0080
# §8). The same release as the `hosted-cosign` CI job, fetched and checked in the `cosign` stage above.
COPY --from=cosign /out/cosign /usr/local/bin/cosign
# The CLI binaries, when the build was given them (the `cli` stage above): read only, executable.
# A mount rather than a `COPY --from=cli`: the directory exists only when there is something in it.
# `/opt/tranibor/cli/` (ADR 0226, R9b); the link under the former directory is gone since 0.34.0.
USER root
RUN --mount=type=bind,from=cli,target=/mnt/cli \
    if [ -f /mnt/cli/manifest.json ]; then \
      mkdir -p /opt/tranibor/cli \
      && cp /mnt/cli/* /opt/tranibor/cli/ \
      && chmod 0644 /opt/tranibor/cli/* \
      && find /opt/tranibor/cli -name 'tranibor-*' ! -name '*.json' -exec chmod 0755 {} +; \
    fi
# The runner's binaries (S89-26b): the same, in `/opt/tranibor/outpost/` (`TRANIBOR_OUTPOST_DIR`).
RUN --mount=type=bind,from=outpost,target=/mnt/outpost \
    if [ -f /mnt/outpost/manifest.json ]; then \
      mkdir -p /opt/tranibor/outpost \
      && cp /mnt/outpost/* /opt/tranibor/outpost/ \
      && chmod 0644 /opt/tranibor/outpost/* \
      && find /opt/tranibor/outpost -name 'tranibor-outpost-*' ! -name '*.json' -exec chmod 0755 {} +; \
    fi
USER 1000
# SkillSpector (ADR 0095): the gate runs it on every version a person publishes.
COPY --from=skillspector /opt/skillspector /opt/skillspector
ENV TRANIBOR_SKILL_SCANNER=skillspector
# The documentation, at the path `TRANIBOR_DOCS_DIR` defaults to (`config.py`): read only.
COPY --from=docs /out /opt/choregos/docs
EXPOSE 8000 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/healthz')"
# One listener, or two with `TRANIBOR_INTERNAL_PORT` (ADR 0319): the same command either way.
CMD ["python", "-m", "tranibor_api.serve"]

# --- Target `worker-local`: the workers of the local install (`compose.yaml`), with the Docker CLI.
#
# The local Docker executor (`executor/local_docker.py`) starts each run as a container by calling
# `docker`. Only the local install builds this target; the published `worker` stays without it.
# Defined BEFORE `worker`, so that a build without `--target` still produces `worker`.
FROM commun AS worker-local
# 29.10.2 is built with Go 1.27.5 (measured with the binary's build info); 28.5.1 linked Go 1.24.8 and
# CVE-2025-68121 (crypto/tls, CRITICAL), which stopped release 0.33.5 at the `-local` images' Trivy gate.
COPY --from=docker:29.10.2-cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439 /usr/local/bin/docker /usr/local/bin/docker
CMD ["python", "-m", "tranibor_orchestrator.worker", "--queues", "orchestrator,executor,tracker,memory"]

# --- Target `worker`: the Temporal workers.
#
# Neither `EXPOSE` nor `HEALTHCHECK`: a worker listens on nothing. The old image inherited the
# API's probe and queried a port 8000 nobody served — the container declared itself `unhealthy`
# permanently, and everything that reads that flag (docker, compose, a scheduler that does not
# use Kubernetes probes) believed it.
FROM commun AS worker
# `git`: a knowledge base synced from a repository fetches it here (S33-04, ADR 0051).
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
# `buildctl`: the executor worker builds hosted zips through the chart's `buildkitd` (S41-13, ADR
# 0080 §9). The client of the very image the chart deploys, pinned by digest: a client and a daemon
# of two releases apart is a combination nobody tested. A bump moves both, and
# `tests/packaging/test_buildctl_in_the_worker_image.py` refuses one without the other.
COPY --from=moby/buildkit:v0.34.1-rootless@sha256:f68752a5a94acfcdad2d07867b7075601a421638e17fc5f28efc1c814d0c4f89 /usr/bin/buildctl /usr/local/bin/buildctl
USER 1000
CMD ["python", "-m", "tranibor_orchestrator.worker", "--queues", "orchestrator,executor,tracker,memory"]


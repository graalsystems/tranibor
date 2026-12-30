# syntax=docker/dockerfile:1
# The `render-check` job image (ADR 0309 §6, S97-04; ADR 0202's pattern): the image the operator maps for the
# render check's pods (`TRANIBOR_JOB_IMAGES`, `{"render-check": "<registry>/tranibor-render-check@sha256:…"}`).
# The pod runs the runner's `render-check` command, which starts `tranibor-render-check` on what the platform
# hands it: so the image is the SAME release's runner image plus the checker, a headless Chromium, LibreOffice
# and Poppler, and it is built FROM the runner the release has just published, so the runner inside always
# matches the platform.
#
#   docker build -f packages/render-check/Dockerfile \
#     --build-arg RUNNER_IMAGE=<registry>/tranibor-runner@sha256:… .
#
# No default: a job image built FROM another release's runner is the mismatch this file exists to avoid.
#
# The checker's dependencies go in a virtual environment of their own, `/opt/render-check`, installed from
# `packages/render-check/requirements.txt` (hashes, exported from `uv.lock` by `make render-check-lock`), so that
# the runner's environment (`/app/.venv`) stays the release's own, byte for byte: the build proves it. The
# browser goes in `/opt/render-check/browsers`, the platform's page libraries in `/opt/render-check/libs`; the
# checker finds both there, and no environment variable of the runner changes.
ARG RUNNER_IMAGE

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS wheel
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
COPY packages/render-check /src/render-check
RUN uv build --wheel --out-dir /dist /src/render-check

FROM ${RUNNER_IMAGE}
USER root
COPY --from=wheel /dist /tmp/dist
COPY packages/render-check/requirements.txt /tmp/render-check-requirements.txt
# LibreOffice draws an export, Poppler its pages, fonts so that both draw text, FFmpeg writes a reel
# (`tranibor-visuals`, ADR 0399); then the checker by hash, its
# browser and the browser's system libraries, and the command linked by name like the runner's own.
RUN set -eux; \
    uv pip freeze --python /app/.venv/bin/python > /tmp/runner-before.txt; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      libreoffice-impress libreoffice-writer libreoffice-calc poppler-utils ffmpeg \
      fonts-dejavu-core fonts-liberation2; \
    uv venv /opt/render-check --python /usr/local/bin/python3.12; \
    VIRTUAL_ENV=/opt/render-check uv pip install --require-hashes --no-deps --no-cache \
      -r /tmp/render-check-requirements.txt; \
    VIRTUAL_ENV=/opt/render-check uv pip install --no-deps --no-cache /tmp/dist/*.whl; \
    PLAYWRIGHT_BROWSERS_PATH=/opt/render-check/browsers \
      /opt/render-check/bin/playwright install --with-deps --only-shell chromium; \
    chmod -R a+rX /opt/render-check; \
    rm -rf /var/lib/apt/lists/*; \
    ln -sf /opt/render-check/bin/tranibor-render-check /usr/local/bin/tranibor-render-check; \
    ln -sf /opt/render-check/bin/tranibor-visuals /usr/local/bin/tranibor-visuals; \
    cd /tmp && tranibor-render-check --help >/dev/null; tranibor-visuals --help >/dev/null; \
    soffice --version; pdftoppm -v; ffmpeg -v error -encoders | grep -q libx264; \
    tranibor-runner --help >/dev/null; \
    uv pip freeze --python /app/.venv/bin/python > /tmp/runner-after.txt; \
    cmp /tmp/runner-before.txt /tmp/runner-after.txt; \
    rm -rf /tmp/dist /tmp/render-check-requirements.txt /tmp/runner-before.txt /tmp/runner-after.txt
# The libraries a page may load from `/libs/` (the kit, Chart.js, the fonts), as the content host serves them:
# after the environment, which `uv venv` creates in an empty directory.
COPY apps/api/src/tranibor_api/content/libs /opt/render-check/libs
WORKDIR /workspace
USER 1000

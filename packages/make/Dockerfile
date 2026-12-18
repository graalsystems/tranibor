# syntax=docker/dockerfile:1
# The `make` job image (ADR 0309 §5, S97-08; ADR 0202's pattern): the image the operator maps for the job step of
# Ask's `make` task (`TRANIBOR_JOB_IMAGES`, `{"make": "<registry>/tranibor-make@sha256:…"}`). The step runs
# `tranibor-make`, which runs the script the person confirmed on the discussion's files.
#
# It is built FROM the render check's image of the same release (`packages/render-check/Dockerfile`), itself FROM
# the release's runner: so the runner inside always matches the platform, and the headless Chromium, LibreOffice
# and Poppler ADR 0309 §5 asks for are the ones the render check opens a revision with, installed once.
#
#   docker build -f packages/render-check/Dockerfile --build-arg RUNNER_IMAGE=<runner>@sha256:… -t <rc> .
#   docker build -f packages/make/Dockerfile --build-arg RENDER_CHECK_IMAGE=<rc>@sha256:… .
#
# No default: a job image built FROM another release's image is the mismatch this file exists to avoid.
#
# What a script may import (pandas, openpyxl, python-pptx, python-docx, XlsxWriter) goes in a virtual environment
# of its own, `/opt/make`, installed from `packages/make/requirements.txt` (hashes, exported from `uv.lock` by
# `make make-lock`), so that the runner's environment (`/app/.venv`) and the render check's (`/opt/render-check`)
# stay what they were, byte for byte: the build proves both.
ARG RENDER_CHECK_IMAGE

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS wheel
COPY --from=ghcr.io/astral-sh/uv:0.5.11@sha256:0ac957607303916420297a4c9c213bb33fbd3c888f9cd7f4f7273596ebf42b85 /uv /usr/local/bin/uv
COPY packages/make /src/make
RUN uv build --wheel --out-dir /dist /src/make

FROM ${RENDER_CHECK_IMAGE}
USER root
COPY --from=wheel /dist /tmp/dist
COPY packages/make/requirements.txt /tmp/make-requirements.txt
RUN set -eux; \
    uv pip freeze --python /app/.venv/bin/python > /tmp/runner-before.txt; \
    uv pip freeze --python /opt/render-check/bin/python > /tmp/render-check-before.txt; \
    uv venv /opt/make --python /usr/local/bin/python3.12; \
    VIRTUAL_ENV=/opt/make uv pip install --require-hashes --no-deps --no-cache -r /tmp/make-requirements.txt; \
    VIRTUAL_ENV=/opt/make uv pip install --no-deps --no-cache /tmp/dist/*.whl; \
    chmod -R a+rX /opt/make; \
    ln -sf /opt/make/bin/tranibor-make /usr/local/bin/tranibor-make; \
    cd /tmp && tranibor-make --help >/dev/null; \
    /opt/make/bin/python -I -c "import pandas, openpyxl, pptx, docx, xlsxwriter"; \
    soffice --version; pdftoppm -v; tranibor-render-check --help >/dev/null; \
    tranibor-runner --help >/dev/null; \
    uv pip freeze --python /app/.venv/bin/python > /tmp/runner-after.txt; \
    uv pip freeze --python /opt/render-check/bin/python > /tmp/render-check-after.txt; \
    cmp /tmp/runner-before.txt /tmp/runner-after.txt; \
    cmp /tmp/render-check-before.txt /tmp/render-check-after.txt; \
    rm -rf /tmp/dist /tmp/make-requirements.txt /tmp/runner-*.txt /tmp/render-check-*.txt
WORKDIR /workspace
USER 1000

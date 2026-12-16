# SPDX-License-Identifier: Apache-2.0
"""#2583: a secret in a request's URL never reaches the API's container log through uvicorn.

uvicorn's access and error records are stdlib logging records: they never go through structlog's chain,
where `redact_known_secrets` lives, and the access record carries the request's path with its query
string. `configure_logging` puts a filter on both loggers; the records are built here exactly as
uvicorn's HTTP protocol builds them, and formatted by uvicorn's own formatter.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator

import pytest
from tranibor_api.logging import SERVER_LOGGERS, ScrubServerRecords, configure_logging
from tranibor_core.redaction import forget_secrets, remember_secret
from uvicorn.logging import AccessFormatter
from uvicorn.protocols.utils import get_path_with_query_string

SUBSCRIPTION = "sk-ant-oat01-" + "Zq7" * 30  # gitleaks:allow
TRIGGER = "trigger-token-" + "k3" * 16  # gitleaks:allow
CONNECTOR = "connector-secret-" + "v9" * 12  # gitleaks:allow


@pytest.fixture
def access_log() -> Iterator[io.StringIO]:
    """uvicorn's access logger with uvicorn's access formatter, as `uvicorn` sets them up before the app."""
    written = io.StringIO()
    access, error = logging.StreamHandler(written), logging.StreamHandler(written)
    access.setFormatter(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s'))
    handlers = dict(zip(SERVER_LOGGERS, (access, error), strict=True))
    loggers = [logging.getLogger(name) for name in SERVER_LOGGERS]
    kept = [(lg, lg.level, list(lg.filters), lg.propagate) for lg in loggers]
    for logger in loggers:
        logger.addHandler(handlers[logger.name])
        logger.setLevel(logging.INFO)
        logger.propagate = False
    yield written
    for logger, level, filters, propagate in kept:
        logger.removeHandler(handlers[logger.name])
        logger.setLevel(level)
        logger.filters[:] = filters
        logger.propagate = propagate
    forget_secrets()


def _request(query: str) -> None:
    """What `uvicorn.protocols.http.h11_impl` writes when it answers a request."""
    scope = {"path": "/api/v1/anything", "raw_path": b"/api/v1/anything", "query_string": query.encode()}
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:59274",
        "GET",
        get_path_with_query_string(scope),  # type: ignore[arg-type]
        "1.1",
        404,
    )


def test_an_access_record_carries_no_secret_of_its_query_string(access_log: io.StringIO) -> None:
    for logger in (logging.getLogger(name) for name in SERVER_LOGGERS):
        logger.filters.clear()
    configure_logging("INFO", json_logs=True)
    remember_secret(CONNECTOR)
    _request(f"{SUBSCRIPTION}&token={TRIGGER}&key={CONNECTOR}&page=2")
    logging.getLogger("uvicorn.error").warning("upstream failed for /hooks?%s", SUBSCRIPTION)
    written = access_log.getvalue()
    for secret in (SUBSCRIPTION, TRIGGER, CONNECTOR):
        assert secret not in written, f"{secret[:12]}… reached the server's log: {written}"
    assert '127.0.0.1:59274 - "GET /api/v1/anything?' in written and "page=2" in written
    assert 'HTTP/1.1" 404' in written, "the record keeps the shape uvicorn's formatter unpacks"
    assert "upstream failed for /hooks?" in written


def test_configuring_twice_installs_one_filter() -> None:
    configure_logging("INFO", json_logs=True)
    configure_logging("INFO", json_logs=True)
    # Other filters may sit on these loggers (the content pages' address filter): count this one.
    for name in SERVER_LOGGERS:
        scrubbers = [f for f in logging.getLogger(name).filters if isinstance(f, ScrubServerRecords)]
        assert len(scrubbers) == 1, name

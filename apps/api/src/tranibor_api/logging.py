# SPDX-License-Identifier: Apache-2.0
"""Structured JSON logging (keys `project`, `work_item`, `run_id`, `stage`)."""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog

from .content.address import redact as redact_page_addresses


def redact_known_secrets(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Mask, in every string of a log line, the secret values this process resolved (ADR 0058):
    a connector secret that an exception text or a debug line would carry out of the process. The address
    of a page a model wrote is cut too (ADR 0301): behind a proxy that rewrites `Host`, it is a path like any
    other."""
    from tranibor_core.redaction import redact_known

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return redact_page_addresses(redact_known(value))
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return type(value)(clean(v) for v in value)
        return value

    return {k: clean(v) for k, v in event_dict.items()}


#: The stdlib loggers of the HTTP server: their records never go through structlog's chain, and the access
#: record carries the request's path with its query string (#2583).
SERVER_LOGGERS = ("uvicorn.access", "uvicorn.error")


#: The query of an address a provider sends a browser back to: every `…/callback`, and the GitHub App's
#: `…/github/setup`. As it was sent, or percent-encoded inside another address (a person who is not signed in
#: goes through `/auth/login?redirect_to=…`).
_SIGN_IN_RETURN = re.compile(r"""(?i)(?:/|%2f)(?:callback|github(?:/|%2f)setup)(?:\?|%3f)[^\s"'<>]+""")
#: What such a query proves: the one-time code, and the `state` that ties it to the browser that asked.
_RETURN_PROOF = re.compile(r"(?i)([?&](?:code|state)=)[^&]+")
_ENCODED_RETURN_PROOF = re.compile(r"(?i)((?:%3f|%26)(?:code|state)%3d)(?:(?!%26)[^&])+")


def scrub_sign_in_returns(text: str) -> str:
    """`text` without the `code` and `state` of the sign-in returns it holds. By address and not by name: a
    list filtered by `?state=blocked` stays readable."""
    from tranibor_core.redaction import REDACTED

    def masked(found: re.Match[str]) -> str:
        query = _RETURN_PROOF.sub(rf"\g<1>{REDACTED}", found.group(0))
        return _ENCODED_RETURN_PROOF.sub(rf"\g<1>{REDACTED}", query)

    return _SIGN_IN_RETURN.sub(masked, text)


def scrub_text(text: str) -> str:
    """`text` without a subscription token (ADR 0264), a secret this process resolved (ADR 0058), a known
    token shape, the value of a secret-named parameter (`?token=…`) or what a sign-in return proves."""
    from tranibor_core.redaction import redact
    from tranibor_core.subscription_credentials import scrub

    return redact_page_addresses(scrub_sign_in_returns(redact(scrub(text)[0])))


class ScrubServerRecords(logging.Filter):
    """Rewrites a server record's message and arguments through `scrub_text`, keeping their shape: uvicorn's
    access formatter unpacks its five arguments by position."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(scrub_text(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: scrub_text(v) if isinstance(v, str) else v for k, v in record.args.items()}
        return True


def scrub_server_logs() -> None:
    """Installs `ScrubServerRecords` once on each server logger. A logger's filter applies to every record
    it creates, whatever handler or formatter uvicorn configured before the application was loaded."""
    for name in SERVER_LOGGERS:
        server = logging.getLogger(name)
        if not any(isinstance(f, ScrubServerRecords) for f in server.filters):
            server.addFilter(ScrubServerRecords())


def configure_logging(level: str = "INFO", json_logs: bool = True) -> None:
    logging.basicConfig(
        format="%(message)s", stream=sys.stdout, level=getattr(logging, level.upper(), logging.INFO)
    )
    scrub_server_logs()
    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        redact_known_secrets,
    ]
    processors.append(structlog.processors.JSONRenderer() if json_logs else structlog.dev.ConsoleRenderer())
    # The list instance is kept, its contents replaced. A logger cached at first use holds the list
    # it was created with: a second configuration in one process (a second lifespan, a test suite)
    # that brought a new list would leave every cached logger on the old chain, out of reach of the
    # new one and of `structlog.testing.capture_logs`, which fills the current list in place (#1717).
    kept: list[Any] = structlog.get_config()["processors"]
    kept[:] = processors
    structlog.configure(
        processors=kept,
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper(), logging.INFO)),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "choregos") -> Any:
    return structlog.get_logger(name)


def bind(**kwargs: Any) -> None:
    """Attaches keys to the logging context of the current request."""
    structlog.contextvars.bind_contextvars(**kwargs)


def clear() -> None:
    structlog.contextvars.clear_contextvars()

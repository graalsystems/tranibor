# SPDX-License-Identifier: Apache-2.0
"""A failure of the infrastructure, told apart from a failure of the work (ADR 0008).

An activity that fails because a service could not be reached (the database, the model gateway, the
cluster's API, a forge) says so in its failure's details; the interpreter then waits for the service
instead of dying (`workflows.interpreter_parts.outage`). Everything else (a refusal, a bug, a 4xx) keeps
failing as before: the list below is closed, and what it does not name is not an outage.
"""

from __future__ import annotations

import socket
from typing import Any

import httpx
from sqlalchemy import exc as sql
from temporalio.exceptions import ApplicationError
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor
from tranibor_adapters.errors import NotReachableError, UpstreamError

#: The key, in an `ApplicationError`'s details, that names the service an activity could not reach.
UNREACHABLE = "unreachable"
#: The service's name when the failure does not say which it is: never a host or an address, which
#: the work item's page would show.
SOMETHING = "a platform service"
#: The answers that say "not now": the service is down, restarting, overloaded or rate limiting.
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
_SERVICES = {
    "litellm": "the model gateway",
    "openrouter": "the model gateway",
    "openai_compatible": "the model gateway",
    "kubernetes": "the cluster's API",
    "github": "the source control",
    "gitlab": "the source control",
}
_DEPTH = 8


def unreachable_service(error: BaseException) -> str | None:
    """The service `error` says could not be reached, or `None` when it is no outage.

    The chain of causes is read from the outside in, and the first link that says something decides:
    a service that answered 4xx refused, whatever led there."""
    cause: BaseException | None = error
    for _ in range(_DEPTH):
        if cause is None:
            return None
        if isinstance(cause, NotReachableError):
            return None  # the tool works and refuses this person
        if isinstance(cause, UpstreamError) and cause.status_code is not None:
            if cause.status_code in TRANSIENT_STATUSES:
                return _SERVICES.get(cause.service, SOMETHING)
            return None
        if isinstance(cause, httpx.HTTPStatusError):
            return SOMETHING if cause.response.status_code in TRANSIENT_STATUSES else None
        if isinstance(cause, httpx.UnsupportedProtocol | httpx.LocalProtocolError):
            return None  # our own request is wrong
        if isinstance(cause, httpx.TransportError | ConnectionError | TimeoutError | socket.gaierror):
            return SOMETHING
        if isinstance(cause, sql.OperationalError | sql.InterfaceError | sql.TimeoutError):
            return "the database"
        if isinstance(cause, sql.DBAPIError) and cause.connection_invalidated:
            return "the database"
        cause = cause.__cause__ or (None if cause.__suppress_context__ else cause.__context__)
    return None


class _Inbound(ActivityInboundInterceptor):
    async def execute_activity(self, input: ExecuteActivityInput) -> Any:
        try:
            return await super().execute_activity(input)
        except ApplicationError:
            raise  # the activity already said what this failure is
        except Exception as error:
            service = unreachable_service(error)
            if service is None:
                raise
            # The same type and message as the default conversion, so what reads them still does.
            raise ApplicationError(str(error), {UNREACHABLE: service}, type=type(error).__name__) from error


class OutageInterceptor(Interceptor):
    """Marks an activity's outage in its failure. Every worker that runs the interpreter's activities
    has it (`worker.build_workers`)."""

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:
        return _Inbound(next)

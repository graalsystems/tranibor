# SPDX-License-Identifier: Apache-2.0
"""How a door's tool runs a REST route's own function (ADR 0311 points 3 and 4).

The project and work item tools call the function the REST API serves, as the person, so the rights, the
validation, the services and the audit rows are the route's. Here only what the door adds around it: a
savepoint (a refusal leaves nothing half done), the `canal: mcp` of every audit row the route writes, and the
route's refusal handed to the model in the words the console would show.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from ..audit import through
from ..errors import ApiError

if TYPE_CHECKING:
    from .tools import Context

#: The `canal` the route's audit rows carry when the door called it.
CHANNEL = "mcp"


def refusal_of(error: ApiError) -> str:
    """`409 State conflict: a run of this work item is in progress: …`, and a 422's first field errors."""
    text = f"{error.status_code} {error.title}: {error.detail or error.title}"
    problems = [
        f"{'.'.join(str(part) for part in entry.get('loc') or ())}: {entry.get('msg')}".lstrip(": ")
        for entry in error.errors[:5]
        if isinstance(entry, dict) and entry.get("msg")
    ]
    return text + (f" ({'; '.join(problems)})" if problems else "")


async def call_route[T](ctx: Context, call: Callable[[], Awaitable[T]]) -> T:
    """One route function, as the person, in a savepoint, its audit rows marked `canal: mcp`."""
    from .tools import ToolRefused

    try:
        async with ctx.session.begin_nested():
            with through(CHANNEL):
                return await call()
    except ApiError as error:
        raise ToolRefused(refusal_of(error)) from error


def body_of[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    """The route's request body, validated as the route validates it: a defect is the route's 422."""
    from .tools import ToolRefused

    try:
        return model.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'body'}: {e['msg']}" for e in error.errors())
        raise ToolRefused(f"422 Unprocessable entity: {problems}") from error

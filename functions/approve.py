"""Lambda handlers for the Approve and Decline buttons. Not model tools; not on the Gateway.

The authenticated backend invokes them after it has verified the technician's sign-in token, with
the event {"technician_id": str, "action_id": str, "session_id": str}. Any other shape is
rejected before a table is read. The server clock decides expiry.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agent.approval import approve_action, decline_action

_FIELDS = frozenset({"technician_id", "action_id", "session_id"})


def _parse(event: Any) -> tuple[str, str, str] | None:
    if not isinstance(event, dict) or set(event) != _FIELDS:
        return None
    values = [event[name] for name in ("technician_id", "action_id", "session_id")]
    if not all(isinstance(value, str) and value for value in values):
        return None
    return values[0], values[1], values[2]


def _handle(event: Any, call: Callable[[str, str, str], dict[str, Any]]) -> dict[str, Any]:
    parsed = _parse(event)
    if parsed is None:
        return {"error": "bad_request"}
    return call(*parsed)


def approve_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle(
        event,
        lambda identity, action_id, session: approve_action(
            identity, action_id, session_id=session
        ),
    )


def decline_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle(
        event,
        lambda identity, action_id, session: decline_action(
            identity, action_id, session_id=session
        ),
    )

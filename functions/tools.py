"""Lambda handlers for the six model-visible tools.

Each handler verifies the caller from the propagated access token, checks the arguments against
the tool's own parameter list, and only then calls the tool function with the verified
technician id. Arguments never carry identity.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agent import audit
from agent.refusal import refuse
from agent.store import TableNames, dynamodb_resource
from agent.tools import actions, lookups
from functions.identity import (
    IdentityError,
    VerifiedIdentity,
    custom_value,
    identity_from_context,
    session_from_context,
)

R14_MESSAGE = (
    "No verified sign-in, so no action: your identity could not be verified and no fleet "
    "data is available."
)

# tool -> (function, ordered parameter names)
TOOLS: dict[str, tuple[Callable[..., dict[str, Any]], tuple[str, ...]]] = {
    "list_my_tickets": (lookups.list_my_tickets, ()),
    "get_ticket": (lookups.get_ticket, ("ticket_id",)),
    "list_lab_machines": (lookups.list_lab_machines, ("lab_id",)),
    "get_machine_status": (lookups.get_machine_status, ("machine_id",)),
    "request_restart": (actions.request_restart, ("machine_id", "ticket_id", "reason")),
    "add_ticket_note": (actions.add_ticket_note, ("ticket_id", "note")),
}


def _refuse_identity(session: str, tool: str, reason: str) -> dict[str, Any]:
    audit.write(session, "identity_refused", tool, "R14", "refused:" + reason)
    return dict(refuse("R14", R14_MESSAGE))


def _technician_exists(identity: VerifiedIdentity) -> bool:
    table = dynamodb_resource().Table(TableNames.from_env().technicians)
    item = table.get_item(Key={"technician_id": identity.technician_id}, ConsistentRead=True)
    return "Item" in item


def _tool_name_matches(context: Any, tool: str) -> bool:
    name = custom_value(context, "bedrockAgentCoreToolName")
    return isinstance(name, str) and name.endswith("___" + tool)


def _handle(tool: str, event: Any, context: Any) -> dict[str, Any]:
    function, params = TOOLS[tool]
    session = session_from_context(context)
    if not _tool_name_matches(context, tool):
        audit.write(session, "tool_mismatch", tool, None, "rejected")
        return {"error": "bad_request", "message": "tool name mismatch"}
    try:
        identity = identity_from_context(context)
    except IdentityError as error:
        return _refuse_identity(session, tool, error.reason)
    if not _technician_exists(identity):
        return _refuse_identity(session, tool, "unknown_technician")

    args = event if isinstance(event, dict) else {}
    unexpected = sorted(str(key) for key in args if key not in params)
    missing = [name for name in params if name not in args]
    if (
        not isinstance(event, dict)
        or unexpected
        or missing
        or not all(isinstance(value, str) for value in args.values())
    ):
        audit.write(session, "bad_arguments", tool, None, "rejected:" + ",".join(unexpected))
        return {
            "error": "bad_arguments",
            "message": "unexpected or missing arguments",
            "unexpected": unexpected,
        }
    try:
        return function(
            identity.technician_id, *(args[name] for name in params), session_id=session
        )
    except Exception:
        audit.write(session, "tool_failed", tool, None, "error")
        return {"error": "tool_failed"}


def list_my_tickets_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("list_my_tickets", event, context)


def get_ticket_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("get_ticket", event, context)


def list_lab_machines_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("list_lab_machines", event, context)


def get_machine_status_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("get_machine_status", event, context)


def request_restart_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("request_restart", event, context)


def add_ticket_note_handler(event: Any, context: Any) -> dict[str, Any]:
    return _handle("add_ticket_note", event, context)

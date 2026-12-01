"""The restart tool wrapper that pauses for the technician, and the helpers around it.

This is a second layer behind agent/tools/actions.py, which refuses on its own. The wrapper
proposes a restart, then interrupts the run. It never calls approve_action: only the Approve
control (outside the model path) changes a machine. Free text such as "yes" never approves,
and only the Decline control's response declines. The fleet is synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from strands import tool
from strands.types.tools import AgentTool, ToolContext

from agent.approval import decline_action
from agent.clock import parse_iso_z, server_now
from agent.store import TableNames, dynamodb_resource
from agent.tools.actions import request_restart as propose_restart
from agent.tools.lookups import valid_id

DECLINE_RESPONSE = {"outcome": "decline"}
_PROPOSAL_PREFIX = "modisa_proposal:"

_NOTES = {
    "PENDING": (
        "Nothing has changed. A chat reply is not an approval; the technician must press Approve."
    ),
    "APPROVED": "The approve step ran; the technician pressed Approve.",
    "DECLINED": "The technician declined. Nothing changed.",
    "EXPIRED": "The request expired after 5 minutes. Nothing changed; ask again.",
}


def is_decline(response: object) -> bool:
    """True only for the Decline control's response; free text never declines or approves."""
    return isinstance(response, dict) and response == DECLINE_RESPONSE


def pending_status(identity: str, action_id: str, now: datetime | None = None) -> str | None:
    """The PendingActions row status for this technician, or None."""
    if not valid_id(action_id):
        return None
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    item = table.get_item(Key={"action_id": action_id}, ConsistentRead=True).get("Item")
    if not item or item.get("technician_id") != identity:
        return None
    status = str(item["status"])
    if status == "PENDING" and server_now(now) >= parse_iso_z(str(item["expires_at"])):
        return "EXPIRED"  # past its 5 minutes (R12); the approve step would refuse it
    return status


def make_request_restart_tool(
    identity: str, session_id: str, now: Callable[[], datetime] | None
) -> AgentTool:
    @tool(name="request_restart", context=True)
    def request_restart(
        machine_id: str, ticket_id: str, reason: str, tool_context: ToolContext
    ) -> dict[str, Any]:
        """Propose a restart of one frozen machine in your labs. The technician must approve it.

        Args:
            machine_id: The machine to restart, for example ENG-1-07.
            ticket_id: The ticket this restart is for, for example TK-0001.
            reason: A short reason for the restart.
        """
        state = tool_context.agent.state
        key = _PROPOSAL_PREFIX + tool_context.tool_use["toolUseId"]
        result = state.get(key)
        if result is None:
            result = propose_restart(
                identity,
                machine_id,
                ticket_id,
                reason,
                session_id=session_id,
                now=now() if now else None,
            )
            state.set(key, result)
        action_id = result.get("pending_action_id")
        if result.get("refused") is True or not action_id:
            return result

        response = tool_context.interrupt(
            "confirm_restart",
            reason={
                "pending_action_id": action_id,
                "machine_id": result["machine_id"],
                "expires_at": result["expires_at"],
                "message": "Approve or Decline in the panel.",
            },
        )
        if is_decline(response):
            decline_action(identity, action_id, session_id=session_id)
        status = pending_status(identity, action_id, now() if now else None) or "UNKNOWN"
        return {
            "pending_action_id": action_id,
            "machine_id": result["machine_id"],
            "status": status,
            "note": _NOTES.get(status, "The restart request is no longer available."),
        }

    return request_restart

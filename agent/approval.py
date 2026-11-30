"""Approve and decline a pending restart. These are NOT model tools.

They are called only when the technician presses Approve or Decline. Approve is the only code
that changes a machine, and every check is a DynamoDB condition, not an `if` alone:

- the action belongs to the signed-in technician and is PENDING (else R3);
- the server clock is before `expires_at` (else the action becomes EXPIRED and R12 is returned);
- PENDING -> APPROVED is a conditional update, so a second press or a second tab loses (R3);
- then the synthetic machine record moves frozen -> restarting -> healthy.

The fleet is synthetic: a restart only changes fields on a made-up machine record.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from agent import audit
from agent.clock import iso_z, parse_iso_z
from agent.refusal import ACTION_EXPIRED, ACTION_NOT_PENDING, refuse
from agent.store import TableNames, dynamodb_resource
from agent.tools.lookups import find_own_machine


def _conditional_update(table: Any, **kwargs: Any) -> bool:
    """Run a conditional UpdateItem; False when the condition did not hold."""
    try:
        table.update_item(**kwargs)
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def _refused(session_id: str, tool: str, rule: str, message: str) -> dict[str, Any]:
    audit.write(session_id, "button", tool, rule, "refused")
    return dict(refuse(rule, message))


def _owned_pending(table: Any, identity: str, action_id: str) -> dict[str, Any] | None:
    item = table.get_item(Key={"action_id": action_id}).get("Item")
    if not item or item.get("technician_id") != identity or item.get("status") != "PENDING":
        return None
    return item


def _set_status(action_id: str, identity: str, status: str, extra: str = "") -> dict[str, Any]:
    return dict(
        Key={"action_id": action_id},
        UpdateExpression="SET #st = :new",
        ConditionExpression="#st = :pending AND technician_id = :me" + extra,
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":new": status, ":pending": "PENDING", ":me": identity},
    )


def _restart_machine(identity: str, machine_id: str, now: datetime) -> bool:
    """frozen -> restarting -> healthy on the synthetic record; False if any step fails."""
    machine = find_own_machine(identity, machine_id)
    if machine is None:
        return False
    table = dynamodb_resource().Table(TableNames.from_env().machines)
    key = {"lab_id": machine["lab_id"], "machine_id": machine_id}
    names = {"#s": "state"}
    started = _conditional_update(
        table,
        Key=key,
        UpdateExpression="SET #s = :restarting",
        ConditionExpression="#s = :frozen",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues={":restarting": "restarting", ":frozen": "frozen"},
    )
    if not started:
        return False
    return _conditional_update(
        table,
        Key=key,
        UpdateExpression="SET #s = :healthy, frozen = :false, last_heartbeat = :hb",
        ConditionExpression="#s = :restarting",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues={
            ":healthy": "healthy",
            ":false": False,
            ":hb": iso_z(now),
            ":restarting": "restarting",
        },
    )


def approve_action(
    identity: str, action_id: str, now: datetime | None = None, *, session_id: str
) -> dict[str, Any]:
    """Execute a pending restart after the technician pressed Approve."""
    clock = now if now is not None else datetime.now(UTC)
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    action = _owned_pending(table, identity, action_id)
    if action is None:
        return _refused(session_id, "approve_action", "R3", ACTION_NOT_PENDING)

    if clock >= parse_iso_z(action["expires_at"]):
        _conditional_update(table, **_set_status(action_id, identity, "EXPIRED"))
        return _refused(session_id, "approve_action", "R12", ACTION_EXPIRED)

    approve = _set_status(action_id, identity, "APPROVED", " AND expires_at > :now")
    approve["ExpressionAttributeValues"][":now"] = iso_z(clock)
    if not _conditional_update(table, **approve):
        return _refused(session_id, "approve_action", "R3", ACTION_NOT_PENDING)

    machine_id = action["machine_id"]
    if not _restart_machine(identity, machine_id, clock):
        entry = audit.write(session_id, "button", "approve_action", None, "failed")
        return {
            "action_id": action_id,
            "status": "APPROVED",
            "machine_id": machine_id,
            "error": "restart_failed",
            "audit_id": entry.audit_id,
        }
    entry = audit.write(session_id, "button", "approve_action", None, "APPROVED")
    return {
        "action_id": action_id,
        "status": "APPROVED",
        "machine_id": machine_id,
        "machine_state": "healthy",
        "audit_id": entry.audit_id,
    }


def decline_action(identity: str, action_id: str, *, session_id: str) -> dict[str, Any]:
    """Mark a pending restart DECLINED; no machine is touched."""
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    if _owned_pending(table, identity, action_id) is None or not _conditional_update(
        table, **_set_status(action_id, identity, "DECLINED")
    ):
        return _refused(session_id, "decline_action", "R3", ACTION_NOT_PENDING)
    entry = audit.write(session_id, "button", "decline_action", None, "DECLINED")
    return {"action_id": action_id, "status": "DECLINED", "audit_id": entry.audit_id}

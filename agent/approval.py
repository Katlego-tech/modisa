"""Approve and decline a pending restart. These are NOT model tools.

They are called only when the technician presses Approve or Decline. Approve is the only code
that changes a machine, and every check is a DynamoDB condition, not an `if` alone:

- the action belongs to the signed-in technician and is PENDING (else R3; a CANCELLED or
  DECLINED action is never approved);
- the server clock is before `expires_at` (else the action becomes EXPIRED and R12 is returned);
- PENDING -> APPROVED and the machine -> restarting happen in ONE transaction, each with its
  condition, so a second press or a second tab loses (R3), and an action is never approved
  without its machine starting the restart (a machine no longer frozen refuses with R2);
- then the synthetic restart completes: restarting -> healthy.

The fleet is synthetic: a restart only changes fields on a made-up machine record.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError

from agent import audit
from agent.clock import iso_z, parse_iso_z, server_now
from agent.refusal import (
    ACTION_EXPIRED,
    ACTION_NOT_PENDING,
    MACHINE_NOT_IN_LABS,
    NOT_FROZEN,
    refuse,
)
from agent.store import TableNames, dynamodb_resource
from agent.tools.actions import FROZEN_HEARTBEAT_S
from agent.tools.lookups import find_own_machine, valid_id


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
    if not valid_id(action_id):
        return None
    item = table.get_item(Key={"action_id": action_id}, ConsistentRead=True).get("Item")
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


def _release_lock(machine_id: str, action_id: str) -> None:
    """Best effort: let the next proposal for this machine in. The lock also expires on its own."""
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    _conditional_update(
        table,
        Key={"action_id": f"lock#{machine_id}"},
        UpdateExpression="SET released = :true",
        ConditionExpression="active_action_id = :id",
        ExpressionAttributeValues={":true": True, ":id": action_id},
    )


def _approve_and_start(
    identity: str, action_id: str, machine: dict[str, Any], clock: datetime
) -> str | None:
    """One transaction: PENDING -> APPROVED and the machine -> restarting, or neither.

    Returns None on success, else the rule that refuses: R3 when the action is no longer the
    technician's pending one, R2 when the machine is no longer frozen.
    """
    names = TableNames.from_env()
    # The resource's client serializes plain Python values, as the Table API does.
    client = dynamodb_resource().meta.client
    cutoff = iso_z(clock - timedelta(seconds=FROZEN_HEARTBEAT_S))
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": names.pending_actions,
                        "Key": {"action_id": action_id},
                        "UpdateExpression": "SET #st = :approved",
                        "ConditionExpression": (
                            "#st = :pending AND technician_id = :me AND expires_at > :now"
                        ),
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":approved": "APPROVED",
                            ":pending": "PENDING",
                            ":me": identity,
                            ":now": iso_z(clock),
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": names.machines,
                        "Key": {
                            "lab_id": machine["lab_id"],
                            "machine_id": machine["machine_id"],
                        },
                        "UpdateExpression": "SET #s = :restarting",
                        "ConditionExpression": (
                            "#s <> :restarting AND "
                            "(frozen = :true OR #s = :frozen OR last_heartbeat <= :cutoff)"
                        ),
                        "ExpressionAttributeNames": {"#s": "state"},
                        "ExpressionAttributeValues": {
                            ":restarting": "restarting",
                            ":frozen": "frozen",
                            ":true": True,
                            ":cutoff": cutoff,
                        },
                    }
                },
            ]
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        codes = [reason.get("Code") for reason in error.response.get("CancellationReasons", [])]
        if codes[:1] == ["ConditionalCheckFailed"]:
            return "R3"
        if codes[1:2] == ["ConditionalCheckFailed"]:
            return "R2"
        raise
    return None


def _finish_restart(machine: dict[str, Any], clock: datetime) -> bool:
    """The synthetic restart completes: restarting -> healthy, with a fresh heartbeat."""
    table = dynamodb_resource().Table(TableNames.from_env().machines)
    return _conditional_update(
        table,
        Key={"lab_id": machine["lab_id"], "machine_id": machine["machine_id"]},
        UpdateExpression="SET #s = :healthy, frozen = :false, last_heartbeat = :hb",
        ConditionExpression="#s = :restarting",
        ExpressionAttributeNames={"#s": "state"},
        ExpressionAttributeValues={
            ":healthy": "healthy",
            ":false": False,
            ":hb": iso_z(clock),
            ":restarting": "restarting",
        },
    )


def approve_action(
    identity: str, action_id: str, now: datetime | None = None, *, session_id: str
) -> dict[str, Any]:
    """Execute a pending restart after the technician pressed Approve."""
    clock = server_now(now)
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    action = _owned_pending(table, identity, action_id)
    if action is None:
        return _refused(session_id, "approve_action", "R3", ACTION_NOT_PENDING)

    if clock >= parse_iso_z(action["expires_at"]):
        _conditional_update(table, **_set_status(action_id, identity, "EXPIRED"))
        return _refused(session_id, "approve_action", "R12", ACTION_EXPIRED)

    machine = find_own_machine(identity, action["machine_id"])
    if machine is None:
        return _refused(session_id, "approve_action", "R4", MACHINE_NOT_IN_LABS)

    refused_by = _approve_and_start(identity, action_id, machine, clock)
    if refused_by == "R3":
        return _refused(session_id, "approve_action", "R3", ACTION_NOT_PENDING)
    if refused_by == "R2":
        return _refused(session_id, "approve_action", "R2", NOT_FROZEN)

    machine_id = action["machine_id"]
    _release_lock(machine_id, action_id)
    if not _finish_restart(machine, clock):
        entry = audit.write(session_id, "button", "approve_action", None, "failed")
        return {
            "action_id": action_id,
            "status": "APPROVED",
            "machine_id": machine_id,
            "machine_state": "restarting",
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
    action = _owned_pending(table, identity, action_id)
    if action is None or not _conditional_update(
        table, **_set_status(action_id, identity, "DECLINED")
    ):
        return _refused(session_id, "decline_action", "R3", ACTION_NOT_PENDING)
    _release_lock(action["machine_id"], action_id)
    entry = audit.write(session_id, "button", "decline_action", None, "DECLINED")
    return {"action_id": action_id, "status": "DECLINED", "audit_id": entry.audit_id}


def cancel_action(identity: str, action_id: str, *, session_id: str, reason: str) -> dict[str, Any]:
    """Stop a pending restart from the system side (for example after a guardrail stop).

    PENDING -> CANCELLED, so Approve refuses it afterwards. No machine is touched.
    """
    table = dynamodb_resource().Table(TableNames.from_env().pending_actions)
    action = _owned_pending(table, identity, action_id)
    update = _set_status(action_id, identity, "CANCELLED")
    update["UpdateExpression"] += ", cancel_reason = :reason"
    update["ExpressionAttributeValues"][":reason"] = reason
    if action is None or not _conditional_update(table, **update):
        audit.write(session_id, "system", "cancel_action", "R3", "refused")
        return dict(refuse("R3", ACTION_NOT_PENDING))
    _release_lock(action["machine_id"], action_id)
    entry = audit.write(session_id, "system", "cancel_action", None, "CANCELLED")
    return {"action_id": action_id, "status": "CANCELLED", "audit_id": entry.audit_id}

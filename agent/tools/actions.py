"""Tools that propose or annotate: a restart is only proposed, never carried out (synthetic data).

request_restart writes a PendingAction and nothing else; the technician must approve it.
add_ticket_note appends to one of the technician's own tickets.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

from agent.clock import iso_z, parse_iso_z, server_now
from agent.refusal import (
    MACHINE_NOT_IN_LABS,
    NOT_FROZEN,
    RESTART_ALREADY_WAITING,
    TICKET_NOT_YOURS,
    refuse,
)
from agent.store import TableNames, dynamodb_resource
from agent.tools.lookups import find_own_machine, find_own_ticket, finish, plain, valid_id

FROZEN_HEARTBEAT_S = 600
_PENDING_MINUTES = 5
_TTL_GRACE_S = 3600
_MAX_NOTE_CHARS = 1000
_LOCK_PREFIX = "lock#"
_PROPOSAL_NOTE = "Nothing has changed. The technician must press Approve."
_CONFLICT_ATTEMPTS = 3


def request_restart(
    identity: str,
    machine_id: str,
    ticket_id: str,
    reason: str,
    *,
    session_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    clock = server_now(now)
    machine = find_own_machine(identity, machine_id)
    if machine is None:
        return finish(session_id, "request_restart", dict(refuse("R4", MACHINE_NOT_IN_LABS)))
    age = (clock - parse_iso_z(machine["last_heartbeat"])).total_seconds()
    if not (machine["frozen"] is True or age >= FROZEN_HEARTBEAT_S):
        return finish(session_id, "request_restart", dict(refuse("R2", NOT_FROZEN)))

    if find_own_ticket(identity, ticket_id) is None:
        return finish(session_id, "request_restart", dict(refuse("R4", TICKET_NOT_YOURS)))

    expires = clock + timedelta(minutes=_PENDING_MINUTES)
    action_id = "act-" + uuid.uuid4().hex[:12]
    ttl = int(expires.timestamp()) + _TTL_GRACE_S
    action_row = {
        "action_id": action_id,
        "technician_id": identity,
        "machine_id": machine_id,
        "ticket_id": ticket_id,
        "status": "PENDING",
        "expires_at": iso_z(expires),
        "ttl": ttl,
    }
    lock_row = {
        "action_id": _LOCK_PREFIX + machine_id,
        "active_action_id": action_id,
        "technician_id": identity,
        "machine_id": machine_id,
        "expires_at": iso_z(expires),
        "ttl": ttl,
        "kind": "machine_lock",
        "synthetic": True,
    }
    existing = _write_proposal(lock_row, action_row, iso_z(clock))
    if existing is None:
        result = {
            "pending_action_id": action_id,
            "machine_id": machine_id,
            "status": "PENDING",
            "expires_at": iso_z(expires),
            "note": _PROPOSAL_NOTE,
        }
    elif existing["technician_id"] == identity:
        result = {
            "pending_action_id": existing["active_action_id"],
            "machine_id": machine_id,
            "status": "PENDING",
            "expires_at": existing["expires_at"],
            "note": _PROPOSAL_NOTE,
        }
    else:
        result = dict(refuse("R2", RESTART_ALREADY_WAITING))
    return finish(session_id, "request_restart", result)


def _write_proposal(
    lock_row: dict[str, Any], action_row: dict[str, Any], now_iso: str
) -> dict[str, Any] | None:
    """Write the machine lock and the action row in one transaction.

    Returns None when both were written. When the machine already has a live lock, nothing is
    written and the lock that is in the way is returned (DynamoDB hands it back with the failure,
    so this role needs PutItem only).
    """
    names = TableNames.from_env()
    client = dynamodb_resource().meta.client
    items = [
        {
            "Put": {
                "TableName": names.pending_actions,
                "Item": lock_row,
                "ConditionExpression": (
                    "attribute_not_exists(action_id) OR expires_at <= :now OR released = :true"
                ),
                "ExpressionAttributeValues": {":now": now_iso, ":true": True},
                "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
            }
        },
        {
            "Put": {
                "TableName": names.pending_actions,
                "Item": action_row,
                "ConditionExpression": "attribute_not_exists(action_id)",
            }
        },
    ]
    for attempt in range(_CONFLICT_ATTEMPTS):
        try:
            client.transact_write_items(TransactItems=items)
        except ClientError as error:
            if error.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            reasons = error.response.get("CancellationReasons") or [{}]
            code = reasons[0].get("Code")
            if code == "TransactionConflict" and attempt + 1 < _CONFLICT_ATTEMPTS:
                time.sleep(0.05 * (attempt + 1))
                continue
            if code != "ConditionalCheckFailed" or "Item" not in reasons[0]:
                raise
            deserializer = TypeDeserializer()
            return {
                key: deserializer.deserialize(value) for key, value in reasons[0]["Item"].items()
            }
        return None
    raise RuntimeError("restart proposal could not be written")  # pragma: no cover


def add_ticket_note(identity: str, ticket_id: str, note: str, *, session_id: str) -> dict[str, Any]:
    if not valid_id(ticket_id):
        return finish(session_id, "add_ticket_note", dict(refuse("R4", TICKET_NOT_YOURS)))
    if not isinstance(note, str) or not note.strip() or len(note) > _MAX_NOTE_CHARS:
        return finish(session_id, "add_ticket_note", {"error": "invalid_argument"})
    table = dynamodb_resource().Table(TableNames.from_env().tickets)
    try:
        response = table.update_item(
            Key={"technician_id": identity, "ticket_id": ticket_id},
            UpdateExpression="SET notes = list_append(if_not_exists(notes, :empty), :n)",
            ConditionExpression="attribute_exists(ticket_id)",
            ExpressionAttributeValues={":empty": [], ":n": [note]},
            ReturnValues="UPDATED_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return finish(session_id, "add_ticket_note", dict(refuse("R4", TICKET_NOT_YOURS)))
    notes = plain(response["Attributes"]["notes"])
    result = {"ticket_id": ticket_id, "notes_count": len(notes), "synthetic": True}
    return finish(session_id, "add_ticket_note", result)

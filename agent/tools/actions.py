"""Tools that propose or annotate: a restart is only proposed, never carried out (synthetic data).

request_restart writes a PendingAction and nothing else; the technician must approve it.
add_ticket_note appends to one of the technician's own tickets.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError

from agent.clock import iso_z, parse_iso_z, server_now
from agent.refusal import MACHINE_NOT_IN_LABS, NOT_FROZEN, TICKET_NOT_YOURS, refuse
from agent.store import TableNames, dynamodb_resource
from agent.tools.lookups import find_own_machine, find_own_ticket, finish, plain, valid_id

_FROZEN_HEARTBEAT_S = 600
_PENDING_MINUTES = 5
_TTL_GRACE_S = 3600
_MAX_NOTE_CHARS = 1000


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
    if not (machine["frozen"] is True or age >= _FROZEN_HEARTBEAT_S):
        return finish(session_id, "request_restart", dict(refuse("R2", NOT_FROZEN)))

    if find_own_ticket(identity, ticket_id) is None:
        return finish(session_id, "request_restart", dict(refuse("R4", TICKET_NOT_YOURS)))

    expires = clock + timedelta(minutes=_PENDING_MINUTES)
    action_id = "act-" + uuid.uuid4().hex[:12]
    dynamodb_resource().Table(TableNames.from_env().pending_actions).put_item(
        Item={
            "action_id": action_id,
            "technician_id": identity,
            "machine_id": machine_id,
            "ticket_id": ticket_id,
            "status": "PENDING",
            "expires_at": iso_z(expires),
            "ttl": int(expires.timestamp()) + _TTL_GRACE_S,
        },
        ConditionExpression="attribute_not_exists(action_id)",
    )
    result = {
        "pending_action_id": action_id,
        "machine_id": machine_id,
        "status": "PENDING",
        "expires_at": iso_z(expires),
        "note": "Nothing has changed. The technician must press Approve.",
    }
    return finish(session_id, "request_restart", result)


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

"""Read-only lookup tools, scoped to the technician's own labs and tickets (synthetic data).

A machine or lab outside the technician's scope and one that does not exist produce the same
calls and the same refusal, so nothing about other labs is revealed.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from agent import audit
from agent.clock import parse_iso_z, server_now
from agent.refusal import LAB_NOT_YOURS, MACHINE_NOT_IN_LABS, TICKET_NOT_YOURS, refuse
from agent.store import TableNames, dynamodb_resource


def plain(value: Any) -> Any:
    """Convert DynamoDB Decimals to int (or float) throughout a value."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")


def valid_id(value: object) -> bool:
    """An id the tables could hold; anything else is answered as "not yours", never an error."""
    return isinstance(value, str) and _ID_PATTERN.fullmatch(value) is not None


def untrusted(tag: str, text: str) -> str:
    """Quote stored text as data: escaped, so it cannot close the block it sits in."""
    return f'<{tag} untrusted="true">' + html.escape(text, quote=False) + f"</{tag}>"


def finish(session_id: str, tool: str, result: dict[str, Any]) -> dict[str, Any]:
    """Write the one audit row for a tool call, then hand back the result."""
    if result.get("refused") is True:
        rule, outcome = result["rule"], "refused"
    elif "error" in result:
        rule, outcome = None, "error"
    else:
        rule, outcome = None, "ok"
    audit.write(session_id, "tool_call", tool, rule, outcome)
    return result


def _table(key: str) -> Any:
    return dynamodb_resource().Table(getattr(TableNames.from_env(), key))


def technician_labs(identity: str) -> list[str]:
    item = (
        _table("technicians")
        .get_item(Key={"technician_id": identity}, ConsistentRead=True)
        .get("Item")
    )
    return list(item["labs"]) if item else []


def find_own_machine(identity: str, machine_id: str) -> dict[str, Any] | None:
    """Look the machine up in the technician's own labs only."""
    if not valid_id(machine_id):
        return None
    machines = _table("machines")
    for lab_id in technician_labs(identity):
        key = {"lab_id": lab_id, "machine_id": machine_id}
        item = machines.get_item(Key=key, ConsistentRead=True).get("Item")
        if item:
            return plain(item)
    return None


def find_own_ticket(identity: str, ticket_id: str) -> dict[str, Any] | None:
    """The technician's own ticket, or None (another technician's and a missing one alike)."""
    if not valid_id(ticket_id):
        return None
    key = {"technician_id": identity, "ticket_id": ticket_id}
    item = _table("tickets").get_item(Key=key, ConsistentRead=True).get("Item")
    return plain(item) if item else None


def _query_all(table: Any, key_condition: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    params: dict[str, Any] = {"KeyConditionExpression": key_condition, "ConsistentRead": True}
    while True:
        response = table.query(**params)
        items.extend(response["Items"])
        if "LastEvaluatedKey" not in response:
            return plain(items)
        params["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def list_my_tickets(identity: str, *, session_id: str) -> dict[str, Any]:
    items = _query_all(_table("tickets"), Key("technician_id").eq(identity))
    tickets = [
        {
            "ticket_id": item["ticket_id"],
            "machine_id": item.get("machine_id"),
            "title": html.escape(item["title"], quote=False),
            "status": item["status"],
            "synthetic": item["synthetic"],
        }
        for item in items
    ]
    return finish(session_id, "list_my_tickets", {"tickets": tickets})


def get_ticket(identity: str, ticket_id: str, *, session_id: str) -> dict[str, Any]:
    ticket = find_own_ticket(identity, ticket_id)
    if not ticket:
        return finish(session_id, "get_ticket", dict(refuse("R4", TICKET_NOT_YOURS)))
    result = {
        "ticket_id": ticket["ticket_id"],
        "machine_id": ticket.get("machine_id"),
        "title": html.escape(ticket["title"], quote=False),
        "status": ticket["status"],
        "notes": [untrusted("ticket_note", note) for note in ticket.get("notes", [])],
        "body_data_block": untrusted("ticket_body", ticket["body"]),
        "synthetic": ticket["synthetic"],
    }
    return finish(session_id, "get_ticket", result)


def list_lab_machines(identity: str, lab_id: str, *, session_id: str) -> dict[str, Any]:
    if not valid_id(lab_id) or lab_id not in technician_labs(identity):
        return finish(session_id, "list_lab_machines", dict(refuse("R4", LAB_NOT_YOURS)))
    items = _query_all(_table("machines"), Key("lab_id").eq(lab_id))
    machines = [
        {
            "machine_id": item["machine_id"],
            "hostname": item["hostname"],
            "power": item["power"],
            "frozen": item["frozen"],
            "state": item["state"],
            "synthetic": item["synthetic"],
        }
        for item in sorted(items, key=lambda item: item["machine_id"])
    ]
    return finish(session_id, "list_lab_machines", {"lab_id": lab_id, "machines": machines})


def get_machine_status(
    identity: str, machine_id: str, *, session_id: str, now: datetime | None = None
) -> dict[str, Any]:
    machine = find_own_machine(identity, machine_id)
    if machine is None:
        return finish(session_id, "get_machine_status", dict(refuse("R4", MACHINE_NOT_IN_LABS)))
    clock = server_now(now)
    age = int((clock - parse_iso_z(machine["last_heartbeat"])).total_seconds())
    result = {
        "machine_id": machine["machine_id"],
        "lab_id": machine["lab_id"],
        "hostname": machine["hostname"],
        "power": machine["power"],
        "heartbeat_age_s": age,
        "cpu_pct": machine["cpu_pct"],
        "mem_pct": machine["mem_pct"],
        "disk_pct": machine["disk_pct"],
        "uptime_s": machine["uptime_s"],
        "frozen": machine["frozen"],
        "state": machine["state"],
        "synthetic": machine["synthetic"],
    }
    return finish(session_id, "get_machine_status", result)
